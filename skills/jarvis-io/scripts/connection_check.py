"""Privacy-minimal diagnostics for Jarvis IO's own extension directory and signed status."""
from __future__ import annotations

import re
import time
from hashlib import sha256

from local_files import decode,require,safe_error

# Release v44 shipped these exact assets. Detect older installations
# without claiming that a running extension has the newer read behavior.
_PRIOR={
    'selection.mjs':'4cbe76a253970906197672cadd0698cd34ac112c09cd948767e8d6fb2c1ed907',
    'auto-worker.mjs':'d585a9a49441de1246369e55493a9b4ae76e184aa0ed89972f6f2deec1373063',
    'popup.mjs':'de4954edad191de334525bd4beef63cba1cfa26e5b932ac4fb8b7873f426b0dd',
}


def local(folder,config):
    import chrome_link as link
    source=link.WEB/'extension'
    target=decode(link.asset(folder/'manifest.json'))
    expected=decode(link.asset(source/'manifest.json'))
    version=target.get('version') if type(target) is dict else None
    from chrome_access import VERSION,OPTIONAL,PREVIOUS,V21,V22,V22_VERSION,V23,V23_BASE
    optional=version in OPTIONAL
    if optional:
        from chrome_update import release
        bundle=release(True)
        expected=decode(bundle['manifest.json'])
    require(type(version) is str and re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){0,3}',version),
            'BAD_EXTENSION_VERSION')
    allowed=[site+'/*' for site in config['sites']]
    origins=target.get('host_permissions')
    hosts=(type(origins) is list and len(origins)==len(allowed) and all(type(k) is str for k in origins)
           and sorted(origins)==sorted(allowed))
    base={k:v for k,v in target.items() if k not in ('version','host_permissions','background','externally_connectable')}
    tree={k:v for k,v in expected.items() if k!='version'}
    background=target.get('background')==dict(service_worker=link.AUTO,type='module')
    local_only=target.get('externally_connectable')==dict(matches=['http://127.0.0.1/jarvis-io/*'])
    files={n:link.asset(folder/n) for n in (*link.ASSETS,link.AUTO)}
    current={n:bundle[n] if optional else link.asset(source/n) for n in files}
    code=files==current
    prior=version in ('20.0.0','20.1.0') and all(
        sha256(raw).hexdigest()==_PRIOR[n] if n in _PRIOR else raw==current[n] for n,raw in files.items())
    if version==V23_BASE:
        prior=all(sha256(raw).hexdigest()==V23[n] if n in V23 else raw==current[n] for n,raw in files.items())
    if version==V22_VERSION:
        prior=all(sha256(raw).hexdigest()==V22[n] if n in V22 else raw==current[n] for n,raw in files.items())
    if version==PREVIOUS:
        prior=all(sha256(raw).hexdigest()==V21[n] if n in V21 else raw==current[n] for n,raw in files.items())
    ready=hosts and background and local_only and base==tree and ((code and version==expected['version']) or prior)
    return dict(disk_version=version,packaged_version=expected['version'],code_matches=code,scope_matches=hosts,
                optional_https_declared=optional and ready,all_https_granted=None,
                local_receiver_matches=local_only,worker_declared=background,manifest_matches=base==tree,
                previous_release=prior,extension_update_available=prior and ready,
                files_verified=ready)


def diagnostic(folder,sites=None,*,live=False,cancelled=None):
    """Only a signed response establishes the running version or site grants."""
    import chrome_link as link
    t=time.perf_counter()
    details=dict(configured=None,connected=None,verified=False,granted=None,ready=None,
                 running_version=None,stage='local_files',requested_live=live,source_pages_opened=0)
    exchange=None
    try:
        config=link.load_config(folder)
        subset=[link.origin(s) for s in sites] if sites else list(config['sites'])
        details.update(local=local(folder,config),configured=len(subset))
        require(details['local']['files_verified'],'EXTENSION_FILES_DIFFER')
        exchange=link.Exchange(config,dict(op='status',sites=subset))
        if not live:
            return details|dict(next_step='CHECK_LIVE_WHEN_NEEDED',
                                ms=round(1000*(time.perf_counter()-t),2))
        details['stage']='local_connection'
        result=link._exchange(exchange,12,cancelled)
        require(exchange.finished and exchange.authenticated and exchange.result==result and result is not None,
                'UNVERIFIED_RESPONSE')
        require(config==link.load_config(folder) and details['local']==local(folder,config),'CHROME_CONFIGURATION_CHANGED')
        permissions=result['granted']
        version=result['version']
        ready=all(permissions)
        details.update(stage='signed_status',verified=True,connected=True,granted=permissions,ready=ready,
                       running_version=version,version_matches=details['local']['disk_version']==version,
                       next_step='READY' if ready else 'SITE_PERMISSION_REQUIRED')
    except Exception as exc:
        code=safe_error(exc)
        if exchange and exchange.authenticated:
            details['stage']='signed_error' if exchange.error else 'configuration_changed'
        elif exchange and exchange.challenge:
            details['stage']='challenge_without_verified_reply'
        if code in ('REQUEST_CANCELLED','CANCELLED','ESC_STOPPED'):hint='STOPPED'
        elif code=='SITE_NOT_PAIRED':hint='CHECK_REQUESTED_ORIGINS'
        elif code in ('SITE_PERMISSION_REQUIRED','HTTPS_ACCESS_REQUIRED'):hint=code
        elif details['stage']=='local_files':hint='CHECK_LOCAL_EXTENSION_FILES'
        elif code=='CHROME_WORKER_DISCONNECTED':hint='CHECK_PROFILE_AND_RELOAD_EXTENSION'
        else:hint='CHECK_CONNECTION'
        details.update(error=code,next_step=hint)
    return details|dict(ms=round(1000*(time.perf_counter()-t),2))
