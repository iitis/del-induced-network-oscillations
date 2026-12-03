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
    repeat=trial(G);
    report_differences(a,repeat,'single_thread_repeat');
    assert(isequaln(a,repeat),'Single-thread repeated runs differ; inspect RNG and state before production.');
    fprintf('SINGLE-THREAD REPEATABILITY PASSED: point=%d\n',id);
    maxNumCompThreads(threads);
    if threads==1, b=repeat; else, b=trial(G); end
    clear repeat
    assert(a.G.simulation.seconds_completed==60 && b.G.simulation.seconds_completed==60 && ...
        strcmp(a.G.simulation.stop_reason,'completed') && ...
        strcmp(b.G.simulation.stop_reason,'completed'),'Thread test stopped early.');
    report_differences(a,b,'thread_comparison');
    assert(isequaln(a,b),'1-thread and allocated-thread results differ; do not start multithreaded production.');
    fprintf('THREAD EQUIVALENCE PASSED: point=%d threads=1 versus %d, 60 biological seconds, exact G and signals.\n',id,threads);
    if strcmp(getenv('CAMPAIGN_CHECK_ARCHIVE'),'1')
        assert(threads==1,'Archive reference test currently requires one thread.');
        folder=fullfile(getenv('CAMPAIGN_RUN'),'points',sprintf('%03d',id),'hour_01');
        meta=jsondecode(fileread(fullfile(folder,'metadata.json')));
        assert(strcmp(meta.input_sha256,rows(id).sha256) && meta.seconds_completed==3600 && ...
            strcmp(meta.identity.matlab,version) && meta.identity.extras==1 && ...
            strcmp(meta.identity.revision,getenv('CAMPAIGN_REVISION')) && ...
            strcmp(meta.identity.initial_seed,getenv('CAMPAIGN_INITIAL_SEED')) && ...
            strcmp(meta.identity.legacy_init,getenv('CAMPAIGN_LEGACY_INIT')), ...
            'Archived reference protocol, version or input does not match the test.');
        archive=matfile(fullfile(folder,'recordings.mat'));
        for field={'A1','A1e','LFP1','LFP2','LTP','LTD','A1unit'}
            name=field{1}; n=60*4000;
            if strcmp(name,'A1unit'), n=60; end
            old=double(archive.(name)(1:n,:));
            now=double(a.(name));
            report_differences(now,old,['archive_reference.' name]);
            assert(isequaln(now,old),'Single-thread recording differs from archived reference: %s',name);
        end
        fprintf('ARCHIVE REFERENCE PASSED: point=%d, first 60 biological seconds of all seven recordings.\n',id);
    end
end

function report_differences(a,b,label)
    if isequaln(a,b), return; end
    if isstruct(a) && isstruct(b) && isscalar(a) && isscalar(b) && isequal(fieldnames(a),fieldnames(b))
        for field=fieldnames(a)'
            name=field{1};
            report_differences(a.(name),b.(name),[label '.' name]);
        end
    elseif isnumeric(a) && isnumeric(b) && isequal(size(a),size(b))
        x=double(a(:)); y=double(b(:)); delta=abs(x-y);
        maximum=0;
        if ~isempty(delta), maximum=max(delta); end
        fprintf('DIFFERENCE %s: class=%s/%s shape=%s differing=%d max_abs=%.17g\n', ...
            label,class(a),class(b),mat2str(size(a)),nnz(~(x==y | (isnan(x) & isnan(y)))),maximum);
    else
        fprintf('DIFFERENCE %s: class=%s/%s shape=%s/%s\n', ...
            label,class(a),class(b),mat2str(size(a)),mat2str(size(b)));
    end
end

function out=trial(G)
    [G,A1,A1e,LFP1,LFP2,LTP,LTD,~,~,~,A1unit]=runSim4quart(G,60,true);
    out=struct('G',G,'A1',A1,'A1e',A1e,'LFP1',LFP1,'LFP2',LFP2, ...
        'LTP',LTP,'LTD',LTD,'A1unit',A1unit);
end
