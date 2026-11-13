"""Apply SDK clock mode before creating/starting the event iterator."""


def apply_clock_mode(device, mode):
    if mode not in {'standalone', 'master', 'slave'}:
        raise ValueError('EVSの時計モードが不正です。')
    facility = device.get_i_camera_synchronization()
    if facility is None:
        if mode != 'standalone':
            raise RuntimeError('このEVSは時計同期に対応していません。時計同期を解除して起動してください。')
        return dict(requested=mode, applied=True, supported=False, readback=None,
                    physical_sync_verified=False)
    if not getattr(facility, 'set_mode_' + mode)():
        raise RuntimeError(f'EVSの時計モード {mode} を適用できません。')
    try:
        actual = str(facility.get_mode()).rsplit('.', 1)[-1].lower()
    except TypeError as exc:
        if 'Unable to convert function return value' not in str(exc) or 'SyncMode' not in str(exc):
            raise
        # Some official SDK builds omit the enum registration. Keep the SDK's
        # successful setter result, explicitly distinguish unavailable readback.
        return dict(requested=mode, applied=True, supported=True, readback=None,
                    readback_verified=False, physical_sync_verified=False,
                    warning='時計モードの設定は成功しましたが、このSDKでは読戻しを確認できません。')
    if actual != mode:
        raise RuntimeError(f'EVS時計モードの読戻しが一致しません: {actual}（要求: {mode}）')
    return dict(requested=mode, applied=True, supported=True, readback=actual, readback_verified=True,
                physical_sync_verified=False)
