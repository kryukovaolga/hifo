function run_hfoapp(hfoapp_dir, edf_file, out_csv, cfg_in)
% Run HFOApp's automatic detection without the GUI, exactly as the "Run" button of the
% Auto Detectors dialog does (GUIs/ConfigAutoDetector.mlapp), and write every event with
% full precision to a CSV file. Called by tools/matlab_reference.py.
%
% hfoapp_dir : HFOApp folder (added with genpath on top of the path, as HFOApp.mlapp does,
%              so its bundled FieldTrip butter/filtfilt/hilbert shadow MATLAB's)
% cfg_in     : struct with fields detector ('hfoapp' | 'ripplelab' | 'ste'), low, high,
%              bptype, notch (0/1), notch_freq, notch_type, notch_bandwidth, epoch ([] =
%              default: length of the whole recording), onset, inclusion, cycles, sd,
%              min_dur_ms, the STE fields (rms_win_ms, rms_sd, rms_min_ms, rms_gap_ms,
%              rms_peaks, rms_peak_sd), the SLL fields (sll_win_ms, sll_percent,
%              sll_min_ms, sll_equal 0/1), the MNI fields (mni_chf_epoch, mni_chf_pct,
%              mni_min_ms, mni_gap_ms, mni_pct, mni_bs_ms, mni_bs_shift, mni_bs_thr,
%              mni_bs_min), seed (rng seed, 'twister', set just before the detection: MNI
%              draws random numbers), channels ({} = all), evtype
%
% STE, SLL: the dialog passes the epoch of the RippleLab Hilbert field (HDEpochEditField),
% not their own; here cfg.epoch is the case's epoch, so the detector function itself is run.

addpath(genpath(hfoapp_dir));

% ---- File -> Open: same statements as the '.edf' branch of Functions/HFOLoadData.m (which
% asks for the file with uigetfile, so it cannot be called without the GUI)
hdr = read_edf(edf_file);
data.mat = read_edf(edf_file, hdr, 1, hdr.nSamples, 1:hdr.nChans);
data.labels = cellfun(@(x) deblank(x), hdr.label, 'uniformoutput', false);
data.srate = hdr.Fs;
srate = data.srate;
xrange = [1, size(data.mat, 2)];          % whole recording (Start/End Time not changed)

% ---- channels in the Display list: all ("<<"), or a subset
if isempty(cfg_in.channels)
    display_items = unique(data.labels, 'stable');
else
    display_items = cfg_in.channels;
end
[~, loc] = ismember(display_items, data.labels);   % first match, as the GUI
labels = data.labels(loc);

% ---- dialog fields -> cfg (the Run callback of the dialog)
cfg = [];
cfg.evtype = cfg_in.evtype;
cfg.bpfreq = [cfg_in.low, cfg_in.high];
cfg.bptype = lower(cfg_in.bptype);
cfg.notch_bandwidth = cfg_in.notch_bandwidth;
if cfg_in.notch
    cfg.notch = 'yes';
    cfg.notch_freq = cfg_in.notch_freq;
    cfg.notch_type = lower(cfg_in.notch_type);
else
    cfg.notch = 'no';
    cfg.notch_freq = [];
    cfg.notch_type = '';
end
epoch = cfg_in.epoch;
if isempty(epoch)
    epoch = diff(xrange) / srate;          % default value of every Epoch field
end
switch cfg_in.detector
    case 'hfoapp'
        cfg.method = 'hil';
        cfg.epoch = epoch;
        cfg.nocycle_thresh = cfg_in.cycles;
        cfg.z_thresh = cfg_in.onset;
        cfg.peak_thresh = cfg_in.inclusion;
        cfg.avg_method = 'mov';
    case 'ripplelab'
        cfg.method = 'hil';
        cfg.epoch = epoch;
        cfg.dur_thresh = cfg_in.min_dur_ms / 1000;
        cfg.z_thresh = cfg_in.sd;
        cfg.peak_thresh = cfg_in.sd;
        cfg.avg_method = 'epoch';
    case 'ste'                             % the dialog's RMS fields, ms -> s as it does
        cfg.method = 'ste';
        cfg.epoch = epoch;
        cfg.rs_win = cfg_in.rms_win_ms / 1000;
        cfg.rs_thresh = cfg_in.rms_sd;
        cfg.rs_min_dur = cfg_in.rms_min_ms / 1000;
        cfg.min_dist = cfg_in.rms_gap_ms / 1000;
        cfg.nocycle_thresh = cfg_in.rms_peaks;
        cfg.peak_thresh = cfg_in.rms_peak_sd;
    case 'sll'                             % the dialog's SLL fields, as it converts them
        cfg.method = 'sll';
        cfg.epoch = epoch;
        cfg.win_len = cfg_in.sll_win_ms / 1000;
        cfg.percent = cfg_in.sll_percent / 100;
        cfg.min_dur = cfg_in.sll_min_ms / 1000;
        if cfg_in.sll_equal
            cfg.do_equal = 'yes';
        else
            cfg.do_equal = 'no';
        end
    case 'mni'                             % the dialog's MNI fields, as it converts them
        cfg.method = 'mni';
        cfg.epoch = epoch;
        cfg.hf_epcoh = cfg_in.mni_chf_epoch;
        cfg.hf_percent = cfg_in.mni_chf_pct / 100;
        cfg.min_win = cfg_in.mni_min_ms / 1000;
        cfg.min_gap = cfg_in.mni_gap_ms / 1000;
        cfg.thresh_percent = cfg_in.mni_pct / 100;
        cfg.bs_win = cfg_in.mni_bs_ms / 1000;
        cfg.bs_shift = cfg_in.mni_bs_shift;
        cfg.bs_thresh = cfg_in.mni_bs_thr;
        cfg.bs_min = cfg_in.mni_bs_min;
end

% ---- detection
rng(cfg_in.seed, 'twister');
evs = HFOAutoDetect(data.mat(loc, xrange(1):xrange(2)), srate, labels, cfg);

% ---- write: channel, start, end (1-based samples), NoCycles, PeakZScore, AvgFreq
fid = fopen(out_csv, 'w');
fprintf(fid, 'channel,start,end,no_cycles,peak_zscore,avg_freq\n');
for k = 1:numel(evs)
    L = evs(k).Location + xrange(1) - 1;
    in = evs(k).info;
    for e = 1:size(L, 1)
        fprintf(fid, '%s,%d,%d,%.17g,%.17g,%.17g\n', evs(k).label, L(e, 1), L(e, 2), ...
            in.NoCycles(e), in.PeakZScore(e), in.AvgFreq(e));
    end
end
fclose(fid);
fprintf('%s: %d channels with events, %d events\n', out_csv, numel(evs), ...
    sum(arrayfun(@(s) size(s.Location, 1), evs)));
end
