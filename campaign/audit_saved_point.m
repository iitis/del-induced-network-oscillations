function audit_saved_point()
% Read-only MAT audit, invoked for one point by node_campaign.py.
    root = getenv('CAMPAIGN_RUN');
    id = str2double(getenv('CAMPAIGN_ID'));
    rows = jsondecode(fileread(fullfile(root,'manifest.json')));
    row = rows(id);
    assert(row.id==id,'Manifest ID mismatch.');
    input = load(row.input,'G');
    base = input.G; clear input
    point = fullfile(root,'points',sprintf('%03d',id));
    folders = dir(fullfile(point,'hour_*'));
    folders = folders([folders.isdir]);
    assert(numel(folders)==12,'Expected twelve committed hours.');
    expected_clock = 60*(base.t2-1)+(base.t1-1);
    count = 0;
    bytes = 0;
    for hour = 1:12
        assert(strcmp(folders(hour).name,sprintf('hour_%02d',hour)),'Hour sequence mismatch.');
        folder = fullfile(point,folders(hour).name);
        meta = jsondecode(fileread(fullfile(folder,'metadata.json')));
        assert(meta.hour==hour && meta.seconds_completed==3600 && ...
            strcmp(meta.stop_reason,'completed') && strcmp(meta.input_sha256,row.sha256) && ...
            strcmp(meta.identity.input_sha256,row.sha256) && meta.identity.point_id==id, ...
            'Invalid hour identity or completion status.');
        if hour==1, identity=meta.identity; end
        assert(isequaln(identity,meta.identity),'Identity changed between hours.');
        for item = {'checkpoint','recordings'}
            name = item{1}; entry=dir(fullfile(folder,[name '.mat']));
            assert(isscalar(entry) && entry.bytes==meta.([name '_bytes']),'MAT size mismatch.');
            bytes=bytes+entry.bytes;
        end
        checkpoint = load(fullfile(folder,'checkpoint.mat'),'G');
        G=checkpoint.G; clear checkpoint
        validate_network_state(G,true);
        restore_simulation_rng(G);
        assert(G.N==base.N && G.Ne==base.Ne && G.D==base.D && ...
            G.lr==base.lr && G.esr==base.esr && G.sm==base.sm,'Model parameter mismatch.');
        assert(G.simulation.seconds_completed==3600 && ...
            G.simulation.seconds_requested==3600 && G.simulation.completed_requested_duration && ...
            strcmp(G.simulation.stop_reason,'completed'),'Invalid checkpoint status.');
        assert(numel(G.A)==numel(base.A)+3600*hour && ...
            numel(G.s_mean)==numel(base.s_mean)+3600*hour,'History length mismatch.');
        actual_clock=60*(G.t2-1)+(G.t1-1);
        assert(actual_clock==expected_clock+3600*hour,'Checkpoint clock mismatch.');
        static_fields={'Adj','delays','delays_dend','delays_ref','pre','aux','ref_duration'};
        for field=static_fields
            name=field{1};
            assert(isequaln(G.(name),base.(name)),'Static network changed: %s',name);
        end
        if isfield(base,'rand_ext') && ~isempty(base.rand_ext)
            cursor=1;
            if isfield(base,'rand_ext_cursor'), cursor=base.rand_ext_cursor; end
            assert(G.rand_ext_cursor==cursor+3600*4000*hour,'External drive cursor mismatch.');
        end
        signals=load(fullfile(folder,'recordings.mat'));
        names={'A1','A1e','LFP1','LFP2'};
        if identity.extras, names=[names,{'LTP','LTD','A1unit'}]; end
        for field=names
            name=field{1}; value=signals.(name);
            if strcmp(name,'A1unit'), shape=[3600,G.N]; else, shape=[3600*4000,1]; end
            assert(isnumeric(value) && isequal(size(value),shape) && ...
                isreal(value) && all(isfinite(value(:))),'Invalid signal: %s',name);
        end
        assert(isa(signals.A1,'uint16') && isa(signals.A1e,'uint16') && ...
            all(signals.A1<=G.N) && all(signals.A1e<=G.Ne) && ...
            all(signals.A1e<=signals.A1),'Invalid spike count ranges.');
        if identity.extras
            unit=double(signals.A1unit);
            counts=sum(reshape(double(signals.A1),4000,3600),1).';
            exc=sum(reshape(double(signals.A1e),4000,3600),1).';
            assert(isa(signals.A1unit,'uint16') && all(unit(:)<=4000) && ...
                isequal(sum(unit,2),counts) && isequal(sum(unit(:,1:G.Ne),2),exc), ...
                'Unit/population activity counts disagree.');
        end
        clear signals value G unit
        count=count+1;
        fprintf('AUDIT HOUR OK: point=%d hour=%d\n',id,hour);
    end
    report=struct('point_id',id,'hours_checked',count,'bytes_read',bytes, ...
        'input_sha256',row.sha256,'identity',identity,'matlab',version,'passed',true);
    path=fullfile(getenv('CAMPAIGN_AUDIT_DIR'),sprintf('point_%03d.json',id));
    fid=fopen(path,'w'); assert(fid>=0,'Cannot save audit report.');
    written=fprintf(fid,'%s\n',jsonencode(report)); close_status=fclose(fid);
    assert(written>0 && close_status==0,'Could not save audit report.');
    fprintf('AUDIT POINT PASSED: %d (%d hours)\n',id,count);
end
