"""Read-only selection and bounded single-node srun workers (Python 3.6+)."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import time

from grid import PROJECT, inside, progress, sha256

# Only new orchestration/audit files may differ from an older engine revision.
ENGINE_FILES = ['runSim4quart.m', 'restore_simulation_rng.m', 'validate_network_state.m',
                'motif_index.m', 'campaign/run_hourly_simulation.m',
                'campaign/prepare_grid_input.m']


def git(*args):
    return subprocess.check_output(['git']+list(args), universal_newlines=True).strip()


def compatible_engine(revision):
    current = git('rev-parse', 'HEAD')
    baseline = git('rev-parse', '--verify', revision+'^{commit}') if revision else current
    for path in ENGINE_FILES:
        if git('rev-parse', current+':'+path) != git('rev-parse', baseline+':'+path):
            raise ValueError('Engine changed relative to {}: {}'.format(baseline, path))
    return current, baseline


def parse_ids(value):
    ids = [int(item) for item in value.split(',')]
    if not ids or len(ids) != len(set(ids)) or any(i < 1 or i > 81 for i in ids):
        raise ValueError('IDs must be unique comma-separated integers in 1..81')
    return ids


def select(rows, run, kind):
    result = []
    for row in rows:
        count, state = progress(run,row)
        if (kind == 'complete' and state == 'complete') or (kind == 'remaining' and state == 'pending'):
            result.append(row['id'])
    return result


def validate_packing(workers, threads, memory_gb, ntasks, cpus_per_task, memory_mb):
    if (workers < 1 or workers > ntasks or threads < 1 or threads > cpus_per_task or memory_gb < 1):
        raise ValueError('Workers, threads or step memory exceed/violate the allocation')
    if memory_mb and workers*memory_gb*1024 > memory_mb:
        raise ValueError('Concurrent srun memory requests exceed node allocation')


def read_resources(path):
    values = {}
    if not path.is_file(): return values
    keys = {'User time (seconds)':'user_cpu_seconds', 'System time (seconds)':'system_cpu_seconds',
            'Maximum resident set size (kbytes)':'max_rss_kib',
            'Percent of CPU this job got':'cpu_percent'}
    for line in path.read_text(encoding='utf-8').splitlines():
        if ': ' not in line: continue
        key, value = line.strip().split(': ', 1)
        if key in keys:
            try: values[keys[key]] = float(value.rstrip('%'))
            except ValueError: pass
    return values


def worker(row, args, folder, launcher_revision, engine_revision):
    point_id = row['id']
    state_dir = args.run/'points'/'{:03d}'.format(point_id)
    if args.action == 'run': state_dir.mkdir(parents=True,exist_ok=True)
    stdout = folder/'point_{:03d}.out'.format(point_id)
    stderr = folder/'point_{:03d}.err'.format(point_id)
    resources = folder/'point_{:03d}.resources'.format(point_id)
    # Lock semantics match the original wrapper; audit also refuses concurrent writers.
    import fcntl
    with (args.run/'locks'/'{}.lock'.format(point_id)).open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'id':point_id,'exit_code':98,'error':'Point already in use'}
        if sha256(inside(Path(row['input']),PROJECT)) != row['sha256']:
            return {'id':point_id,'exit_code':99,'error':'Input SHA-256 mismatch'}
        env = os.environ.copy()
        env.update(CAMPAIGN_RUN=str(args.run), CAMPAIGN_ID=str(point_id),
                   CAMPAIGN_MODE='run', CAMPAIGN_TARGET=str(args.target),
                   CAMPAIGN_EXTRAS=str(args.extras), CAMPAIGN_REVISION=engine_revision,
                   CAMPAIGN_AUDIT_DIR=str(folder),
                   CAMPAIGN_CHECK_ARCHIVE='1' if args.action=='reference-test' else '0',
                   OMP_NUM_THREADS=str(args.threads),
                   MKL_NUM_THREADS=str(args.threads), OPENBLAS_NUM_THREADS=str(args.threads), LC_ALL='C')
        if args.action == 'run':
            config = {'engine_revision':engine_revision,'matlab_module':env.get('MATLAB_MODULE',''),
                      'threads_per_process':args.threads,'extras':args.extras,
                      'legacy_init':env.get('CAMPAIGN_LEGACY_INIT',''),
                      'initial_seed':env.get('CAMPAIGN_INITIAL_SEED','')}
            config_file = state_dir/'packed_execution.json'
            existing = sorted(state_dir.glob('hour_[0-9][0-9]'))
            if config_file.exists():
                if json.loads(config_file.read_text(encoding='utf-8')) != config:
                    raise ValueError('Packed execution settings changed for {}'.format(point_id))
            else:
                # Legacy points may be continued only under their original 1-thread configuration.
                if existing and args.threads != 1:
                    raise ValueError('Existing point requires original single-thread mode: {}'.format(point_id))
                with config_file.open('x',encoding='utf-8') as output:
                    json.dump(config,output,indent=2)
        entry = {'audit':'audit_saved_point','run':'run_hourly_simulation',
                 'thread-test':'check_thread_equivalence',
                 'reference-test':'check_thread_equivalence'}[args.action]
        command = ['srun','--exclusive','--exact','--nodes=1','--ntasks=1',
                   '--cpus-per-task='+str(args.threads),'--mem={}G'.format(args.step_memory_gb),'--cpu-bind=cores',
                   '/usr/bin/time','-v','-o',str(resources),
                   'matlab','-batch',"maxNumCompThreads({}); addpath('campaign'); {};".format(args.threads,entry)]
        started = time.time()
        with stdout.open('w') as out, stderr.open('w') as err:
            code = subprocess.call(command,env=env,stdout=out,stderr=err,pass_fds=(lock.fileno(),))
        return {'id':point_id,'exit_code':code,'elapsed_seconds':time.time()-started,
                'launcher_revision':launcher_revision,'engine_revision':engine_revision,
                'resources':read_resources(resources)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['select','audit','thread-test','reference-test','run'])
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--selection',choices=['complete','remaining'])
    parser.add_argument('--ids',type=parse_ids)
    parser.add_argument('--limit',type=int)
    parser.add_argument('--workers',type=int,default=12)
    parser.add_argument('--threads',type=int,default=4)
    parser.add_argument('--step-memory-gb',type=int,default=12)
    parser.add_argument('--target',type=int,default=1)
    parser.add_argument('--extras',type=int,choices=[0,1],default=1)
    parser.add_argument('--engine-revision',default='')
    args = parser.parse_args()
    args.run = inside(args.run,PROJECT/'runs')
    rows = json.loads((args.run/'manifest.json').read_text(encoding='utf-8'))
    if [r['id'] for r in rows] != list(range(1,82)):
        parser.error('Invalid manifest')
    if args.action == 'select':
        if not args.selection:
            parser.error('--selection required')
        ids = select(rows,args.run,args.selection)
        if args.limit is not None:
            if args.limit < 1: parser.error('--limit must be positive')
            ids = ids[:args.limit]
        print(','.join(map(str,ids)))
        return
    if not os.environ.get('SLURM_JOB_ID') or int(os.environ.get('SLURM_JOB_NUM_NODES','0')) != 1:
        parser.error('Run inside a one-node SLURM allocation using submit_packed.sbatch')
    try:
        validate_packing(args.workers,args.threads,args.step_memory_gb,
                         int(os.environ.get('SLURM_NTASKS','0')),
                         int(os.environ.get('SLURM_CPUS_PER_TASK','0')),
                         int(os.environ.get('SLURM_MEM_PER_NODE','0')))
    except ValueError as error:
        parser.error(str(error))
    if args.target not in range(1,13): parser.error('Invalid target hour')
    if args.action in ('run','reference-test') and args.threads != 1:
        parser.error('This campaign failed exact 1/4-thread equivalence; production and reference-test require --threads=1')
    if git('status','--porcelain','--untracked-files=no'):
        parser.error('Commit tracked modifications before submitting')
    current,engine = compatible_engine(args.engine_revision)
    ids = args.ids if args.ids else select(rows,args.run,'complete' if args.action in ('audit','reference-test') else 'remaining')
    if args.limit is not None:
        if args.limit < 1: parser.error('--limit must be positive')
        ids=ids[:args.limit]
    if not ids: parser.error('No selected points')
    (args.run/'locks').mkdir(exist_ok=True)
    folder=args.run/('audits' if args.action=='audit' else 'packed_logs')/os.environ['SLURM_JOB_ID']
    folder.mkdir(parents=True,exist_ok=False)
    (folder/'launch.json').write_text(json.dumps({
        'ids':ids,'action':args.action,'workers':args.workers,'threads':args.threads,
        'target':args.target,'launcher_revision':current,'engine_revision':engine,
        'step_memory_gb':args.step_memory_gb,
        'thread_settings_note':'Production uses one thread after failed exact 1/4-thread equivalence.'},indent=2),encoding='utf-8')
    print('LAUNCH: {} points={}, workers={}, threads={}, reports={}'.format(args.action,ids,args.workers,args.threads,folder),flush=True)
    results=[]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures={pool.submit(worker,rows[i-1],args,folder,current,engine):i for i in ids}
        for future in as_completed(futures):
            try: result=future.result()
            except Exception as error: result={'id':futures[future],'exit_code':97,'error':str(error)}
            results.append(result)
            (folder/'results.json').write_text(json.dumps(sorted(results,key=lambda r:r['id']),indent=2),encoding='utf-8')
            print('POINT RESULT: '+json.dumps(result),flush=True)
    failed=[r['id'] for r in results if r['exit_code'] != 0]
    print('PACKED {}: {}/{} passed; failed={}'.format(args.action,len(results)-len(failed),len(results),failed),flush=True)
    if failed: raise SystemExit(1)


if __name__ == '__main__':
    main()
