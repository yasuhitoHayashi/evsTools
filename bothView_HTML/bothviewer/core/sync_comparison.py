"""Compare recorded exposure markers without treating PC arrival as sensor time.

Shared-clock automatic mode compares unshifted sensor timestamps directly.
Manual mode uses explicit anchors to define pulse correspondence. Relative mode subtracts the anchor
clock offset; it cannot measure absolute exposure delay. Shared-clock mode retains
that offset but remains conditional on physical synchronization and correct anchors.
"""
import csv
import hashlib
import json
import math
import os
from bisect import bisect_left
from statistics import median

MAX_ROWS = 200_000


def integer(value, name, minimum=0):
    if isinstance(value, bool):
        raise ValueError(name + 'は整数で指定してください。')
    try:
        result = int(value)
        if str(result) != str(value).strip():
            raise ValueError()
    except (ValueError, TypeError):
        raise ValueError(name + 'は整数で指定してください。') from None
    if result < minimum:
        raise ValueError(name + 'が範囲外です。')
    return result


def read_json(path):
    if not os.path.isfile(path):
        return {}
    with open(path, encoding='utf-8-sig') as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError('設定ファイルの形式が不正です: ' + path)
    return data


def read_csv(path, required):
    rows = []
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if not set(required).issubset(reader.fieldnames or []):
            raise ValueError('CSVの必須列がありません: ' + path)
        for row in reader:
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise ValueError(f'CSVは1ファイル{MAX_ROWS:,}行までです。短い試験記録を使用してください。')
    return rows


def fingerprint(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return dict(name=os.path.basename(path), sha256=h.hexdigest(), bytes=os.path.getsize(path))


def load_source(path, epoch):
    if not isinstance(path, str) or not path.strip():
        raise ValueError('MasterとSlaveのセッションフォルダーを指定してください。')
    root = os.path.realpath(os.path.expanduser(path.strip()))
    if not os.path.isabs(path.strip()):
        raise ValueError('セッションフォルダーは絶対パスで指定してください。')
    trigger_path = os.path.join(root, 'evs', 'triggers.csv')
    observed_paths = [os.path.join(root, folder, name) for folder, name in [
        ('evs', 'triggers.csv'), ('frame', 'camera_settings.json'),
        ('evs', 'camera_settings.json'), ('frame', 'frame_events.csv'), ('frame', 'saved_frames.csv')]]
    def snapshot():
        return {p: (os.stat(p).st_size, os.stat(p).st_mtime_ns) for p in observed_paths if os.path.isfile(p)}
    before = snapshot()
    settings_path = os.path.join(root, 'frame', 'camera_settings.json')
    settings = read_json(settings_path)
    external = settings.get('external_trigger') or {}
    inverter = external.get('output_inverter', settings.get('LineInverter'))
    if not isinstance(inverter, bool):
        raise ValueError('frame/camera_settings.jsonに露光出力の反転設定がありません。基準エッジを確定できません。')
    polarity = 0 if inverter else 1
    policy = settings.get('synchronization') or {}
    channel = integer(policy.get('triggerChannel', 0), 'トリガーチャンネル')
    all_edges = read_csv(trigger_path, ('evs_timestamp_us', 'polarity', 'channel_id', 'stream_epoch'))
    if epoch is None:
        possible = [integer(row['stream_epoch'], 'stream_epoch') for row in all_edges
                    if integer(row['polarity'], 'polarity') == polarity and integer(row['channel_id'], 'channel_id') == channel]
        epoch = min(possible) if possible else 0
    edges, epochs = [], set()
    for row in all_edges:
        if integer(row['polarity'], 'polarity') != polarity or integer(row['channel_id'], 'channel_id') != channel:
            continue
        e = integer(row['stream_epoch'], 'stream_epoch')
        epochs.add(e)
        if e == epoch:
            stamp = integer(row['evs_timestamp_us'], 'evs_timestamp_us')
            if edges and stamp <= edges[-1]['time_us']:
                raise ValueError('同じepoch内でEVS時刻が逆行・重複しています。時計リセットを含む記録は比較できません。')
            edges.append(dict(time_us=stamp, trigger_index=integer(row['trigger_index'], 'trigger_index') if row.get('trigger_index') else None, ordinal=len(edges)+1))
    if len(edges) < 3:
        raise ValueError(f'{root}: epoch {epoch}の露光開始信号が3個未満です。利用可能epoch: {sorted(epochs)}')
    frame_path = os.path.join(root, 'frame', 'frame_events.csv')
    audit = dict(available=False, frame_events=None, frame_id_missing=None, incomplete_frames=None,
                 queue_dropped=None, save_failures=None)
    files = [fingerprint(trigger_path), fingerprint(settings_path)]
    if os.path.isfile(frame_path):
        frames = read_csv(frame_path, ('stream_epoch', 'camera_frame_id', 'frame_status'))
        # Frame and EVS epoch numbers are independent. Audit the entire frame log.
        audit.update(available=True, scope='entire_frame_recording_not_evs_epoch', frame_events=len(frames),
                     frame_id_missing=sum(integer(r.get('missing_before') or 0, 'missing_before') for r in frames),
                     incomplete_frames=sum(r['frame_status'] != 'FrameStatus.Complete' for r in frames),
                     queue_dropped=sum(r.get('queue_result') == 'queue_full' for r in frames),
                     frame_epochs=sorted({r['stream_epoch'] for r in frames}))
        files.append(fingerprint(frame_path))
    saved_path = os.path.join(root, 'frame', 'saved_frames.csv')
    if os.path.isfile(saved_path):
        saved = read_csv(saved_path, ('write_ok',))
        audit['save_failures'] = sum(str(r['write_ok']).lower() not in ('1', 'true') for r in saved)
        files.append(fingerprint(saved_path))
    clock_path = os.path.join(root, 'evs', 'camera_settings.json')
    clock = read_json(clock_path).get('clock_synchronization') or {}
    if os.path.isfile(clock_path):
        files.append(fingerprint(clock_path))
    if snapshot() != before:
        raise ValueError('比較中に記録が変更されました。録画と保存処理を停止してから再実行してください。')
    return dict(path=root, epoch=epoch, available_epochs=sorted(epochs), edges=edges,
                reference_polarity=polarity, channel=channel, frame_audit=audit, clock=clock, files=files)


def percentile(values, q):
    ordered = sorted(values)
    pos = (len(ordered)-1) * q
    lo = int(pos)
    return ordered[lo] + (ordered[min(lo+1, len(ordered)-1)]-ordered[lo])*(pos-lo)


def compare_recordings(options):
    if not isinstance(options, dict):
        raise ValueError('比較条件の形式が不正です。')
    master = load_source(options.get('master_path'), integer(options['master_epoch'], 'Master epoch') if options.get('master_epoch') is not None else None)
    slave = load_source(options.get('slave_path'), integer(options['slave_epoch'], 'Slave epoch') if options.get('slave_epoch') is not None else None)
    if master['path'] == slave['path']:
        raise ValueError('MasterとSlaveには異なる記録を指定してください。')
    shared = options.get('shared_clock', False)
    if not isinstance(shared, bool):
        raise ValueError('時計同期の指定が不正です。')
    if shared and not all(s['clock'].get('applied') is True and
                          s['clock'].get('readback_verified') is True and
                          s['clock'].get('readback') == mode
                          for s, mode in [(master, 'master'), (slave, 'slave')]):
        raise ValueError('共通時計での比較には、記録内のEVS時計設定がMaster／Slaveで読戻し確認済みである必要があります。')
    alignment = options.get('alignment', 'auto' if shared else 'manual')
    if alignment not in {'auto', 'manual'} or (alignment == 'auto' and not shared):
        raise ValueError('自動照合には共通時計での比較を選択してください。')
    automatic = alignment == 'auto'
    ma = 0 if automatic else integer(options.get('master_anchor', 1), 'Master基準信号', 1)-1
    sa = 0 if automatic else integer(options.get('slave_anchor', 1), 'Slave基準信号', 1)-1
    m, s = master['edges'], slave['edges']
    if ma >= len(m) or sa >= len(s):
        raise ValueError('基準信号の番号が記録の範囲外です。')
    period = median([b['time_us']-a['time_us'] for a,b in zip(m, m[1:])])
    raw_tolerance = options.get('tolerance_us', min(3000, period*.2))
    if isinstance(raw_tolerance, bool):
        raise ValueError('照合許容差が不正です。')
    try:
        tolerance = float(raw_tolerance)
    except (TypeError, ValueError):
        raise ValueError('照合許容差を数値で指定してください。') from None
    if not math.isfinite(tolerance) or not 0 < tolerance < period*.45:
        raise ValueError(f'照合許容差は0より大きく、基準周期の45%未満（{period*.45:g}µs未満）にしてください。')
    anchor_delta = s[sa]['time_us']-m[ma]['time_us']
    # Never fit/subtract a clock offset in automatic mode. Otherwise an unrelated
    # periodic stream can appear synchronized after a whole-cycle shift.
    matching_offset = 0 if automatic else anchor_delta
    st = [v['time_us']-matching_offset for v in s]
    matched, used, ambiguous = [], set(), []
    last = -1
    for i, edge in enumerate(m):
        t = edge['time_us']
        pos = bisect_left(st, t-tolerance)
        candidates = []
        while pos < len(st) and st[pos] <= t+tolerance:
            if pos > last:
                candidates.append(pos)
            pos += 1
        if len(candidates) != 1:
            if len(candidates)>1:
                ambiguous.append(i+1)
            continue
        j = candidates[0]
        used.add(j);last=j
        delta = s[j]['time_us']-t
        matched.append(dict(comparison_mode='shared_clock' if shared else 'relative',
                            anchor_delta_us=anchor_delta, absolute_sync_verified=False,
                            master_signal=i+1, slave_signal=j+1,
                            master_trigger_index=edge['trigger_index'], slave_trigger_index=s[j]['trigger_index'],
                            master_time_us=t, slave_time_us=s[j]['time_us'],
                            elapsed_s=(t-m[ma]['time_us'])/1e6,
                            delta_us=delta if shared else delta-anchor_delta))
    # Two masters within tolerance of one slave are not a unique correspondence.
    mt = [v['time_us'] for v in m]
    unique = []
    for row in matched:
        target = st[row['slave_signal']-1]
        if bisect_left(mt, target+tolerance+1e-8)-bisect_left(mt, target-tolerance) != 1:
            used.remove(row['slave_signal']-1)
            ambiguous.append(row['master_signal'])
        else:
            unique.append(row)
    matched = unique
    if len(matched) < 3 and automatic:
        raise ValueError('共通時計の時刻で一意に対応する露光信号が3組未満です。Sync配線、起動順、時計設定、記録の重なり、許容差を確認してください。時刻をずらしての自動補正は行いません。')
    if len(matched) < 3:
        raise ValueError('一意に対応する信号が3組未満です。基準信号・epoch・許容差を確認してください。')
    if automatic:
        ma, sa = matched[0]['master_signal']-1, matched[0]['slave_signal']-1
        anchor_delta = s[sa]['time_us']-m[ma]['time_us']
        for row in matched:
            row['anchor_delta_us'] = anchor_delta
            row['elapsed_s'] = (row['master_time_us']-m[ma]['time_us'])/1e6
    for row in matched:
        row['alignment_method'] = 'automatic_common_clock' if automatic else 'manual_anchor'
        row['matching_offset_us'] = matching_offset
    matched_master = {r['master_signal']-1 for r in matched}
    bounds_m = (matched[0]['master_signal']-1, matched[-1]['master_signal']-1)
    bounds_s = (matched[0]['slave_signal']-1, matched[-1]['slave_signal']-1)
    def unmatched(edges, selected, bounds):
        internal, boundary = [], []
        for i,e in enumerate(edges):
            if i not in selected:
                item=dict(signal=i+1, time_us=e['time_us'], trigger_index=e['trigger_index'])
                (internal if bounds[0]<i<bounds[1] else boundary).append(item)
        return dict(internal_count=len(internal), boundary_count=len(boundary), internal=internal, boundary=boundary)
    diffs=[r['delta_us'] for r in matched]
    xs=[r['elapsed_s'] for r in matched]
    meanx=sum(xs)/len(xs); meany=sum(diffs)/len(diffs)
    variance=sum((x-meanx)**2 for x in xs)
    slope=sum((x-meanx)*(y-meany) for x,y in zip(xs,diffs))/variance if variance else 0
    residuals=[y-(meany+slope*(x-meanx)) for x,y in zip(xs,diffs)]
    center=median(diffs)
    for row,residual in zip(matched,residuals):
        row['detrended_residual_us']=residual
    warnings=[
        ('共通時計の未補正時刻を直接照合しています。物理的な時計同期の成立は配線・起動順と併せて確認してください。' if automatic else
         '基準信号の対応は利用者の指定です。等周期信号では整数周期の取り違えを自動検証できません。'),
        '内部の未対応信号は欠落・余分な信号・照合ずれの候補です。原因やEVSイベントそのものの欠落数は確定できません。',
        '露光出力で記録したタイミングの比較です。センサーの全画素の露光同時性を保証しません。',
        '両側で同じ信号が欠落した場合や、露光信号は存在してもEVS映像イベントだけが欠落した場合は、この照合だけでは検出できません。',
        'フレーム保存監査は記録全体が対象です。FrameとEVSのepoch番号は独立しています。',
    ]
    if shared:
        warnings.append('共通時計は記録内のSDK設定と利用者の配線確認を前提としています。物理的な時計同期は自動検証していません。')
    else:
        warnings.append('基準信号の時刻差を差し引いています。絶対的な露光遅延は測定できず、ずれの変化には両EVSの時計差も含まれます。')
    def public(source):
        return {k:v for k,v in source.items() if k != 'edges'} | {'reference_edges':len(source['edges'])}
    return dict(schema_version=1, master=public(master), slave=public(slave),
                mode='shared_clock' if shared else 'relative', absolute_sync_verified=False,
                anchor_correspondence_verified=False,
                alignment_method='automatic_common_clock' if automatic else 'manual_anchor', warnings=warnings,
                parameters=dict(master_anchor=ma+1, slave_anchor=sa+1, anchor_delta_us=anchor_delta,
                                tolerance_us=tolerance, master_period_us=period, matching_offset_us=matching_offset),
                metrics=dict(matched_pairs=len(matched), median_delta_us=center,
                             min_delta_us=min(diffs), max_delta_us=max(diffs),
                             p95_absolute_deviation_us=percentile([abs(d-center) for d in diffs], .95),
                             peak_to_peak_us=max(diffs)-min(diffs), drift_us_per_s=slope,
                             detrended_p95_us=percentile([abs(r) for r in residuals], .95),
                             duration_s=max(xs)-min(xs)),
                master_unmatched=unmatched(m, matched_master, bounds_m),
                slave_unmatched=unmatched(s, used, bounds_s), ambiguous_master_signals=sorted(set(ambiguous)),
                pairs=matched)
