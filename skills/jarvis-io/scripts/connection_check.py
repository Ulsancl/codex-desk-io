"""Privacy-minimal diagnostics for Jarvis IO's own extension directory and signed status."""
from __future__ import annotations

import re
import time

from local_files import decode,require,safe_error


def local(folder,config):
    import chrome_link as link
    source=link.WEB/'extension'
    target=decode(link.asset(folder/'manifest.json'))
    expected=decode(link.asset(source/'manifest.json'))
    version=target.get('version') if type(target) is dict else None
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
    code=all(link.asset(folder/n)==link.asset(source/n) for n in (*link.ASSETS,link.AUTO))
    ready=hosts and background and local_only and code and base==tree
    return dict(disk_version=version,packaged_version=expected['version'],code_matches=code,scope_matches=hosts,
                local_receiver_matches=local_only,worker_declared=background,manifest_matches=base==tree,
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
        elif code=='SITE_PERMISSION_REQUIRED':hint=code
        elif details['stage']=='local_files':hint='CHECK_LOCAL_EXTENSION_FILES'
        elif code=='CHROME_WORKER_DISCONNECTED':hint='CHECK_PROFILE_AND_RELOAD_EXTENSION'
        else:hint='CHECK_CONNECTION'
        details.update(error=code,next_step=hint)
    return details|dict(ms=round(1000*(time.perf_counter()-t),2))
