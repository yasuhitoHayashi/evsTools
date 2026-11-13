"""Hardware assignments for the five supported capture configurations."""
from .bothview_control import control_settings

CAPTURE_MODES = {
    'capture_evs_single': ('EVS×1', 1, 0),
    'capture_evs_dual': ('EVS–EVS', 2, 0),
    'capture_both': ('BothView×1', 1, 1),
    'capture_both_evs': ('BothView–EVS', 2, 1),
    'capture_both_dual': ('BothView–BothView', 2, 2),
}


def capture_configuration(mode, values=None, *, require_cameras=False):
    if mode not in CAPTURE_MODES:
        raise ValueError('撮影構成が不正です。')
    if values is not None and not isinstance(values, dict):
        raise ValueError('構成設定はオブジェクトで指定してください。')
    defaults = dict(role='master', masterUnit='a', evs1='', evs2='', frame1='', frame2='',
                    evsClockSync=False, bothview=control_settings())
    values = values or {}
    if set(values) - set(defaults):
        raise ValueError('不明な構成設定です。')
    result = {**defaults, **values}
    if not isinstance(result['role'], str) or not isinstance(result['masterUnit'], str) or result['role'] not in {'master', 'slave'} or result['masterUnit'] not in {'a', 'b'}:
        raise ValueError('Master／Slaveの指定が不正です。')
    if not isinstance(result['evsClockSync'], bool):
        raise ValueError('EVS時計同期の指定が不正です。')
    for key in ('evs1', 'evs2', 'frame1', 'frame2'):
        if not isinstance(result[key], str) or len(result[key]) > 256:
            raise ValueError('カメラIDは256文字以内の文字列で指定してください。')
        result[key] = result[key].strip()
    _, evs_count, frame_count = CAPTURE_MODES[mode]
    if evs_count == 2:
        result['role'] = 'master'
        if mode == 'capture_both_evs':
            result['masterUnit'] = 'a'
        if result['evs1'] and result['evs1'] == result['evs2']:
            raise ValueError('異なる2台のEVSを指定してください。')
        if require_cameras and not all(result[k] for k in ('evs1', 'evs2')):
            raise ValueError('EVSを2台使う構成では、各EVSのIDを指定してください。')
    if frame_count == 2:
        if result['frame1'] and result['frame1'] == result['frame2']:
            raise ValueError('異なる2台のフレームカメラを指定してください。')
        if require_cameras and not all(result[k] for k in ('frame1', 'frame2')):
            raise ValueError('BothView–BothViewでは、各フレームカメラのIDを指定してください。')
    result['bothview'] = control_settings(result['bothview'])
    # A process receives its immutable per-unit settings explicitly at launch.
    result['bothview']['role'] = result['role']
    return result


def evs_sync_roles(mode, configuration):
    if not configuration['evsClockSync']:
        return ['standalone'] * CAPTURE_MODES[mode][1]
    if CAPTURE_MODES[mode][1] == 1:
        return [configuration['role']]
    return ['master', 'slave'] if configuration['masterUnit'] == 'a' else ['slave', 'master']
