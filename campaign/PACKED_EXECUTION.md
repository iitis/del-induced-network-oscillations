# Recovery audit and single-node packing

Use the `task-hourly-grid` branch. The existing engine and original runner are
unchanged. All output and audit reports remain under the project run directory.
No automatic checkpoint deletion or re-computation of complete points occurs.

## Local checks and deployment

```bash
python3 -m unittest discover -s campaign -p 'test_*.py'
python3 tests/check_repository_static.py
bash -n campaign/submit_packed.sbatch
```

Commit and push these additions, then pull the branch on TASK. Do not edit the
MAT files, manifest, or old hourly metadata. Verify the input adaptation and seed
settings match the original campaign:

```bash
RUN=/users/project1/pt01269/runs/delmean16q_pii005_zoom_12h
export CAMPAIGN_LEGACY_INIT=1
export CAMPAIGN_INITIAL_SEED=1
```

## 1. Read-only MAT audit

```bash
sbatch --time=06:00:00 \
  --output="$RUN/logs/audit_node_%j.out" --error="$RUN/logs/audit_node_%j.err" \
  campaign/submit_packed.sbatch "$RUN" audit
```

One node, twelve concurrent MATLAB processes, four CPUs per process, 180G
requested node memory. Each exclusive srun step has a 12G memory request, leaving
headroom within the allocation. This is a starting pilot allocation, not measured
per-process peak memory. If needed, lower `--ntasks` while retaining the
`workers * cpus-per-task <= 48` and `workers * 12G <= allocation memory` bounds.

The audit selects only complete points. Given the 2026-12-02 status, this is
47 points and 564 pairs of MAT files. All numeric recordings are read and
checked for shape, finite values, spike-count ranges and per-unit/population
count consistency. Every G is loaded, structurally validated and checked for
RNG validity, static-network agreement, simulation status, clock and history
lengths. File sizes and input hashes are checked against metadata/manifest.
No new reference digest of old outputs is available, so this is not proof of
bitwise preservation since the security incident, nor proof of scientific
correctness. It does exercise compressed MAT payloads rather than only headers.

Reports are `audits/JOBID/point_NNN.out/.err/.json` and `results.json`.
Require `PACKED audit: 47/47 passed` and twelve checked hours per report.
Keep the reports; do not delete failed output or partial directories on the basis
of a failed audit. Investigate the specific failing point/hour first.

## 2. Compare thread counts before changing production mode

```bash
python3 campaign/node_campaign.py select --run "$RUN" --selection remaining --limit 12
sbatch --time=02:00:00 \
  --output="$RUN/logs/thread_test_%j.out" --error="$RUN/logs/thread_test_%j.err" \
  campaign/submit_packed.sbatch "$RUN" thread-test --limit 12
```

This compares sixty biological seconds from identical original input using one
versus four MATLAB computational threads. Require exact equality of final G and
all seven recordings. No production hours are written. A passing short test is
evidence for the tested inputs/duration, not a proof of bitwise equality for all
future floating-point operations. If it fails, do not mix threading settings;
review whether to retain single-threaded workers and pack more processes.

## 3. Packed one-hour pilot (only after audit/thread test)

```bash
sbatch --time=24:00:00 \
  --output="$RUN/logs/packed_pilot_%j.out" --error="$RUN/logs/packed_pilot_%j.err" \
  campaign/submit_packed.sbatch "$RUN" run --target 1 --limit 12 \
  --engine-revision f43e828
```

This takes the first twelve still-pending points. The completed 47 points are
excluded. Each MATLAB process uses a separate srun step with non-overlapping
CPU sets and its own point lock/logs. External-drive mode, seed, model parameters,
recording choice and save/commit logic remain those of the original engine.
The wrapper records `maxNumCompThreads`, OpenMP/MKL/BLAS limits and source revision.

`--engine-revision f43e828` is a checked compatibility baseline, not a bypass:
the six engine/source blobs must be byte-identical to that commit, otherwise the
launcher rejects the run. It preserves the identity expected by the existing
runner when only new orchestration files have changed. The actual launcher Git
revision is separately recorded in every job's launch/results report.

`packed_execution.json` fixes threads, module, seed, adaptation and extras for
new packed points. Existing legacy points may only continue in single-threaded
mode and with the baseline revision matching their hourly metadata. The old
runner still checks its full identity. Do not change these JSON records manually.

Pilot logs and results are under `packed_logs/JOBID/`. Per-point stdout still
prints hourly wall time and saved sizes. Inspect node utilization while running:

```bash
sstat -a -j JOBID --format=JobID,AveCPU,MaxRSS
```

If the accounting database is unavailable, process CPU/RAM statistics are also
collected through Slurm's live step service when `sstat` is supported. If that
fails too, ask administrators to measure the pilot node; do not claim efficiency
based only on reserved CPUs. After completion use `sacct` TotalCPU/Elapsed/MaxRSS
when available. Decide worker/thread counts from those measurements. Do not
launch the remaining 34 points as separate full-node jobs.

The driver queues selected points locally, starting a replacement when a worker
finishes. A failed point is reported but does not stop other independent workers;
the overall job exits nonzero if any worker fails. A killed job may leave partial
directories; the original atomic directory commit and recovery rules still apply.
