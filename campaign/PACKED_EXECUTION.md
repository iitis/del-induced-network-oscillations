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

Audit defaults: one node, twelve concurrent MATLAB processes, four CPUs per
process, 180G requested node memory. Each exclusive srun step has a 12G memory
request, leaving headroom within the allocation. This is not a measured
per-process peak memory. The `--step-memory-gb` option can change the step
request. The launcher checks worker/task/CPU limits and ensures the sum of
concurrent step-memory requests fits `SLURM_MEM_PER_NODE` when it is available.
Lowering CPUs per worker alone does not remove a memory bottleneck: e.g. 24
steps requesting 12G each cannot run concurrently in a 180G allocation.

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

## 2. Thread-count result and single-thread repeatability

Job 21734082 compared one versus four threads for the first twelve remaining
inputs. All twelve exited nonzero; the inspected point 45 and 47 logs show the
exact-result inequality, not an initialization or scheduler error. This does
not establish the magnitude or scientific impact of the differences. Production
is now restricted to one computational thread per MATLAB process. Parallelism
comes from independent processes, not multiple threads within a simulation.

The test now first repeats the one-thread calculation from the same original
input. It reports changed field names, differing element counts and maximum
absolute differences when equality fails. With one CPU allocated, both runs
are single-threaded; require exact repeatability before the pilot:

```bash
python3 campaign/node_campaign.py select --run "$RUN" --selection remaining --limit 12
sbatch --ntasks=12 --cpus-per-task=1 --time=02:00:00 \
  --output="$RUN/logs/single_thread_test_%j.out" --error="$RUN/logs/single_thread_test_%j.err" \
  campaign/submit_packed.sbatch "$RUN" thread-test --limit 12
```

Require `SINGLE-THREAD REPEATABILITY PASSED` for each point and
`PACKED thread-test: 12/12 passed`. Both trials simulate sixty biological seconds
from identical input and compare final G and all seven recordings exactly. No
production hours are written. A passing short test is evidence for the tested
inputs/duration, not proof of bitwise equality on other hardware or libraries.

## 3. Packed one-hour pilot (only after audit/thread test)

Before production, also compare single-thread output against the already
archived first minute of complete points. Old jobs requested one CPU and set
OpenMP/MKL variables, but did not call `maxNumCompThreads(1)`; that request alone
does not prove they ran single-threaded. This additional test both repeats the
single-thread calculation and checks all seven recordings against the archived
prefix (normalizing spike-counter storage types only):

```bash
sbatch --ntasks=12 --cpus-per-task=1 --time=02:00:00 \
  --output="$RUN/logs/reference_test_%j.out" --error="$RUN/logs/reference_test_%j.err" \
  campaign/submit_packed.sbatch "$RUN" reference-test --limit 12 \
  --engine-revision f43e828
```

Require `PACKED reference-test: 12/12 passed` and `ARCHIVE REFERENCE PASSED`.
If the test fails, inspect the specific fields and magnitude and resolve the
historical threading protocol before mixing outputs. Do not waive the result
by assuming the differences are harmless round-off. This short reference test
does not prove exact equivalence for all future times or compare hourly final
states, since no historical checkpoint at sixty seconds exists.

```bash
sbatch --ntasks=24 --cpus-per-task=1 --time=24:00:00 \
  --output="$RUN/logs/packed_pilot_%j.out" --error="$RUN/logs/packed_pilot_%j.err" \
  campaign/submit_packed.sbatch "$RUN" run --target 1 --limit 24 \
  --engine-revision f43e828 --step-memory-gb 6
```

This is a proposed pilot after successful single-thread checks, not a job
already submitted. It takes the first 24 pending points, excluding the completed
47. There are 24 simultaneous one-thread workers, with 6G per process (144G in
total), on the exclusive node. The allocation still owns the full node; packing
24 processes is an initial measurement, not a claim of full CPU utilization.
Each MATLAB process uses a separate srun step with non-overlapping
CPU sets and its own point lock/logs. External-drive mode, seed, model parameters,
recording choice and save/commit logic remain those of the original engine.
The wrapper sets `maxNumCompThreads`, OpenMP/MKL/BLAS limits and records source
revision and thread configuration. More than one thread is rejected for `run`.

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
prints hourly wall time and saved sizes. Each srun step wraps MATLAB in
`/usr/bin/time -v`, writing `point_NNN.resources`; this reports user/system CPU
time, CPU percentage and maximum resident memory without requiring slurmdbd.
These values are also extracted into `results.json`. The compute-node image
must provide GNU `/usr/bin/time`.

Inspect node utilization while running:

```bash
sstat -a -j JOBID --format=JobID,AveCPU,MaxRSS
```

If the accounting database is unavailable, process CPU/RAM statistics are also
collected through Slurm's live step service when `sstat` is supported. If that
fails too, ask administrators to measure the pilot node; do not claim efficiency
based only on reserved CPUs. After completion use resource reports and, when
available, `sacct` TotalCPU/Elapsed/MaxRSS. If memory permits, the remaining 34
points could run together as 34 one-thread workers with 4G steps (136G total),
but choose this only after measuring the full-hour pilot and leaving headroom.
Do not
launch the remaining 34 points as separate full-node jobs.

The driver queues selected points locally, starting a replacement when a worker
finishes. A failed point is reported but does not stop other independent workers;
the overall job exits nonzero if any worker fails. A killed job may leave partial
directories; the original atomic directory commit and recovery rules still apply.
