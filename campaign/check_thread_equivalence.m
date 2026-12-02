function check_thread_equivalence()
% Exact short-run comparison of original 1-thread and allocated-thread modes.
    rows=jsondecode(fileread(fullfile(getenv('CAMPAIGN_RUN'),'manifest.json')));
    id=str2double(getenv('CAMPAIGN_ID'));
    raw=load(rows(id).input,'G');
    G=prepare_grid_input(raw.G,getenv('CAMPAIGN_LEGACY_INIT'),getenv('CAMPAIGN_INITIAL_SEED'));
    threads=str2double(getenv('SLURM_CPUS_PER_TASK'));
    old=maxNumCompThreads;
    cleanup=onCleanup(@() maxNumCompThreads(old));
    maxNumCompThreads(1);
    a=trial(G);
    maxNumCompThreads(threads);
    b=trial(G);
    assert(a.G.simulation.seconds_completed==60 && b.G.simulation.seconds_completed==60 && ...
        strcmp(a.G.simulation.stop_reason,'completed') && ...
        strcmp(b.G.simulation.stop_reason,'completed'),'Thread test stopped early.');
    assert(isequaln(a,b),'1-thread and allocated-thread results differ; do not start multithreaded production.');
    fprintf('THREAD EQUIVALENCE PASSED: point=%d threads=1 versus %d, 60 biological seconds, exact G and signals.\n',id,threads);
end

function out=trial(G)
    [G,A1,A1e,LFP1,LFP2,LTP,LTD,~,~,~,A1unit]=runSim4quart(G,60,true);
    out=struct('G',G,'A1',A1,'A1e',A1e,'LFP1',LFP1,'LFP2',LFP2, ...
        'LTP',LTP,'LTD',LTD,'A1unit',A1unit);
end
