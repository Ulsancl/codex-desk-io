"""CLI-only maintenance for a previously paired Jarvis extension. No connection or grant requests."""
from __future__ import annotations
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile,TemporaryDirectory

import chrome_link as link
import chrome_access as access
import connection_check
from local_files import checked_path,decode,encode,read_local,require
from run_state import exclusive

MANIFEST='manifest.json'
ORDER=('selection.mjs','auto-worker.mjs','popup.mjs')
PUBLIC=(*ORDER,'popup.css','popup.html',MANIFEST)
RECEIPT='update.json'
LOCK='.run.lock'
KIT={
    'auto-worker.mjs':'69eb17c65c2ada16a2fd791af25486480f6b1c71ad2248ca92ff16fa245e005c',
    'manifest.json':'ccf6620b35d3bbe9626ed063fc966a17cfa8e9af7d1ce3bfada5996fb5ef3cc4',
    'popup.css':'2d89a5cdadd028fe318b465d68105520cd03dbc687f9d8470c8b0020984e5349',
    'popup.html':'4834539f7a3d45bf8310fe12340c16c2acb53dcb1c6bbe11b3ed8fc39561ca23',
    'popup.mjs':'d9ba0dde9c017fb9c44cac71f228360d58a0a837fa14b32d8e12bfaf4d0864ce',
    'selection.mjs':'3e3722d169d133392c35b20e8780044449adc1974b017916b8be88725aeaf503',
}
OLD=('20.0.0','20.1.0')
VERSION=re.compile(rb'"version"[ \t\r\n]*:[ \t\r\n]*"([0-9.]{1,24})"')
RECORD=re.compile('[0-9a-f]{32}')


def mark(data):return sha256(data).hexdigest()


def tag(raw,value):
    if value in access.OPTIONAL or decode(raw).get('version') in access.OPTIONAL:
        return access.manifest(raw,value)
    found=list(VERSION.finditer(raw))
    require(len(found)==1,'CHECK_EXTENSION_VERSION')
    a,b=found[0].span(1)
    result=raw[:a]+value.encode('ascii')+raw[b:]
    require(decode(result)==decode(raw)|dict(version=value),'CHECK_EXTENSION_VERSION')
    return result


def release(optional=False):
    assets={name:link.asset(link.WEB/'extension'/name) for name in PUBLIC}
    require({k:mark(raw) for k,raw in assets.items()}==KIT,'UNRECOGNIZED_EXTENSION_PACKAGE')
    return access.build(assets) if optional else assets


def current(folder):
    here=checked_path(folder,directory=True)
    require(here.name=='Chrome' and here.parent.name=='JarvisIO','WRONG_EXTENSION_FOLDER')
    entries={p.name for p in here.iterdir()}
    allowed={*PUBLIC,link.PAIR}
    require(entries in (allowed,allowed|{'_metadata'}),'CHECK_EXTENSION_FILES')
    if '_metadata' in entries:checked_path(here/'_metadata',directory=True)
    return {name:link.asset(here/name) for name in (*PUBLIC,link.PAIR)}


def versions(kit,raw,config):
    template=decode(kit[MANIFEST])
    live=decode(raw)
    require(type(live) is dict and live.get('version') in (*OLD,access.BASE,access.PREVIOUS,access.V22_VERSION,access.V23_BASE,template['version']),'BAD_EXTENSION_VERSION')
    hosts=live.get('host_permissions')
    allowed=[s+'/*' for s in config['sites']]
    require(type(hosts) is list and all(type(v) is str for v in hosts) and
            len(set(hosts))==len(hosts) and sorted(hosts)==sorted(allowed),'CHECK_EXTENSION_SCOPE')
    expected=template|dict(version=live['version'],host_permissions=hosts,
          background={'service_worker':link.AUTO,'type':'module'},
          externally_connectable={'matches':['http://127.0.0.1/jarvis-io/*']})
    if template['version']==access.VERSION and live['version'] not in access.OPTIONAL:
        expected['optional_host_permissions']=['http://127.0.0.1/*']
    require(live==expected,'CHECK_EXTENSION_SCOPE')
    return live['version'],template['version']


def fingerprints(version):
    if version==access.PREVIOUS:return access.V21
    if version==access.V23_BASE:return access.V23
    if version==access.V22_VERSION:return access.V22
    return KIT if version==access.BASE else connection_check._PRIOR


def known(scripts,version=None):
    return all(mark(scripts[k])==fingerprints(version)[k] for k in ORDER)


def validate_ref(ref):
    require(type(ref) is str and RECORD.fullmatch(ref),'CHECK_BACKUP_ID')


def backup(root,ref):
    validate_ref(ref)
    return root.parent/('Chrome-backup-'+ref)


def identity(folder,pair,manifest,prior,kit,latest):
    return mark(encode(['jarvis-chrome-v1',str(folder),mark(pair),
                        mark(tag(manifest,prior)),mark(tag(manifest,latest)),
                        [fingerprints(prior)[k] for k in ORDER],[mark(kit[k]) for k in ORDER]]))


def backups(folder,optional=False):
    """Probe only the two exact names derivable from the current pairing. Never search other folders."""
    start=current(folder)
    optional=optional or decode(start[MANIFEST]).get('version') in access.OPTIONAL
    kit=release(optional)
    config=link.load_config(folder,raw=True)
    require(config==decode(start[link.PAIR]),'CHROME_CONFIGURATION_CHANGED')
    live,latest=versions(kit,start[MANIFEST],config)
    items=[]
    for prior in (*OLD,access.BASE,access.PREVIOUS,access.V22_VERSION,access.V23_BASE) if optional else OLD:
        ref=identity(folder,start[link.PAIR],start[MANIFEST],prior,kit,latest)[:32]
        if not os.path.lexists(backup(folder,ref)):continue
        forward=Change(folder,resume=ref,optional=optional)
        reverse=Change(folder,restore=ref,optional=optional)
        items.append(dict(backup_id=ref,prior_version=prior,
                          files_to_update=len(forward.files),files_to_restore=len(reverse.files)))
    require(current(folder)==start,'CHROME_CONFIGURATION_CHANGED')
    return dict(status='inspected',current_version=live,backups=items,read_only=True,opens_browser=False,
                active_version=None,approved_sites_checked=False,changes_permissions=False,changes_pairing=False)


def previous(folder,ref):
    root=checked_path(backup(folder,ref),directory=True)
    names={RECEIPT,LOCK,*ORDER}
    require({p.name for p in root.iterdir()}==names,'CHECK_EXTENSION_BACKUP')
    require(read_local(root/LOCK,{'.lock'},1)==b'1','CHECK_EXTENSION_BACKUP')
    info=decode(link.asset(root/RECEIPT))
    require(type(info) is dict and set(info)=={'schema','prior','identity'} and type(info['schema']) is int
            and info['schema']==1 and info['prior'] in (*OLD,access.BASE,access.PREVIOUS,access.V22_VERSION,access.V23_BASE) and type(info['identity']) is str
            and info['identity'][:32]==ref,'CHECK_EXTENSION_BACKUP')
    scripts={k:link.asset(root/k) for k in ORDER}
    require(known(scripts,info['prior']),'CHECK_EXTENSION_BACKUP')
    return info,scripts


def write_file(file,raw):
    with file.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


class Change:
    def __init__(self,folder,*,restore=None,resume=None,optional=False):
        require(restore is None or resume is None,'CHOOSE_UPDATE_MODE')
        self.folder=checked_path(folder,directory=True)
        self.identity=self.folder.stat()
        self.start=current(self.folder)
        require(type(optional) is bool,'CHECK_EXTENSION_SCOPE')
        self.optional=optional or decode(self.start[MANIFEST]).get('version') in access.OPTIONAL
        self.scope_change=self.optional and decode(self.start[MANIFEST]).get('version') not in access.OPTIONAL
        self.kit=release(self.optional)
        config=link.load_config(self.folder,raw=True)
        require(config==decode(self.start[link.PAIR]),'CHROME_CONFIGURATION_CHANGED')
        self.sites=len(config['sites'])
        manifest=self.start[MANIFEST]
        self.version,self.latest=versions(self.kit,manifest,config)
        require(all(self.start[k]==self.kit[k] for k in ('popup.css','popup.html')),'CHECK_EXTENSION_FILES')
        self.direction='restore' if restore is not None else 'resume' if resume is not None else 'update'
        ref=restore if restore is not None else resume
        self.noop=False
        if ref is None:
            if self.version==self.latest:
                require(all(self.start[k]==self.kit[k] for k in ORDER),'CHECK_EXTENSION_FILES')
                self.noop=True
                return
            require(known(self.start,self.version),'UNRECOGNIZED_EXTENSION_RELEASE')
            self.prior=self.version
            prior_files={k:self.start[k] for k in ORDER}
        else:
            info,prior_files=previous(self.folder,ref)
            self.prior=info['prior']
        self.before=prior_files|{MANIFEST:tag(manifest,self.prior)}
        self.after={k:self.kit[k] for k in ORDER}|{MANIFEST:tag(manifest,self.latest)}
        self.scope=identity(self.folder,self.start[link.PAIR],manifest,self.prior,self.kit,self.latest)
        self.ref=self.scope[:32]
        self.meta=dict(schema=1,prior=self.prior,identity=self.scope)
        self.backup=backup(self.folder,self.ref)
        if ref is not None:
            require(self.ref==ref and self.meta==info,'CHROME_CONFIGURATION_CHANGED')
        require(manifest in (self.before[MANIFEST],self.after[MANIFEST]),'CHECK_EXTENSION_VERSION')
        # Only an exact prefix of the released update can be reconciled. Never
        # replace user code or accept individual hashes drawn from other releases.
        prefix=0
        for name in ORDER:
            if self.start[name]==self.after[name]:prefix+=1
            else:break
        require(all(self.start[n]==self.before[n] for n in ORDER[prefix:]),'CHECK_EXTENSION_FILES')
        self.target=self.before if self.direction=='restore' else self.after
        self.scope_change=(self.version in access.OPTIONAL)!=(decode(self.target[MANIFEST])['version'] in access.OPTIONAL)
        ordering=tuple(reversed(ORDER)) if self.direction=='restore' else ORDER
        self.files=[k for k in (*ordering,MANIFEST) if self.start[k]!=self.target[k]]
        self.noop=not self.files
        self.reviewed=mark(encode(['review-v1',self.scope,self.direction,
                                    [mark(self.start[k]) for k in PUBLIC],self.files]))
        self.check(self.start)

    def check(self,expected):
        require(os.path.samestat(self.identity,checked_path(self.folder,directory=True).stat()) and
                current(self.folder)==expected,'CHROME_CONFIGURATION_CHANGED')
        require(release(self.optional)==self.kit,'UNRECOGNIZED_EXTENSION_PACKAGE')

    def prepare_backup(self):
        if not os.path.lexists(self.backup):
            require(self.direction=='update','CHECK_EXTENSION_BACKUP')
            with TemporaryDirectory(prefix='.jarvis-chrome-',dir=self.folder.parent) as temp:
                staged=Path(temp)/'previous'
                staged.mkdir(mode=0o700)
                for name in ORDER:write_file(staged/name,self.before[name])
                write_file(staged/RECEIPT,encode(self.meta))
                write_file(staged/LOCK,b'1')
                self.check(self.start)
                checked_path(self.backup,directory=True,destination=True)
                os.rename(staged,self.backup)
        self.check_backup()

    def check_backup(self):
        info,assets=previous(self.folder,self.ref)
        require(info==self.meta and all(assets[k]==self.before[k] for k in ORDER),'CHECK_EXTENSION_BACKUP')

    def describe(self):
        status=dict(action=self.direction,current_version=self.version,site_count=self.sites,
                    changes_permissions=self.scope_change and not self.noop,changes_pairing=False,opens_browser=False,
                    optional_https=self.optional and (self.direction!='restore' or self.prior in access.OPTIONAL),grants_requested=False,
                    active_version=None,approved_sites_checked=False,read_only=True)
        if self.noop:
            self.check(self.start)
            return status|dict(status='unchanged',files=[],requires_chrome_reload=None)
        return status|dict(status='planned',target_version=decode(self.target[MANIFEST])['version'],
                           files=self.files.copy(),backup_id=self.ref,reviewed=self.reviewed,
                           requires_chrome_reload=True)

    def apply(self,reviewed):
        require(not self.noop and type(reviewed) is str and reviewed==self.reviewed,'UPDATE_REVIEW_REQUIRED')
        self.check(self.start)
        self.prepare_backup()
        expected=self.start.copy()
        with exclusive(self.backup,True):
            self.check(expected)
            # The backup contains only the three earlier public scripts and
            # integrity metadata. Neither the key file nor the manifest is copied.
            for name in self.files:
                # Prepare just one replacement. If the process exits between
                # switches, no later script or manifest is left in a staging tree.
                raw=self.target[name]
                with NamedTemporaryFile(prefix='.jarvis-next-',suffix='.partial',
                                        dir=self.folder.parent,delete=False) as stream:
                    file=Path(stream.name)
                    identity_data=os.fstat(stream.fileno())
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                moved=False
                try:
                    self.check(expected)
                    target=checked_path(self.folder/name)
                    require(link.asset(target)==expected[name],'CHROME_CONFIGURATION_CHANGED')
                    require(read_local(file,{'.partial'},256*1024)==raw and
                            os.path.samestat(identity_data,checked_path(file).stat()),'COPY_FAILED')
                    os.replace(file,target)
                    moved=True
                finally:
                    if not moved and os.path.lexists(file) and os.path.samestat(identity_data,file.lstat()):
                        if read_local(file,{'.partial'},256*1024)==raw:file.unlink()
                expected[name]=raw
                self.check(expected)
        self.check_backup()
        self.check(expected)
        require(expected[link.PAIR]==self.start[link.PAIR],'CHROME_CONFIGURATION_CHANGED')
        local=connection_check.local(self.folder,link.load_config(self.folder))
        require(local['files_verified'] and local['disk_version']==decode(self.target[MANIFEST])['version'],
                'CHECK_EXTENSION_FILES')
        return dict(status='verified',action=self.direction,read_only=False,opens_browser=False,
                    previous_version=self.version,disk_version=local['disk_version'],backup_id=self.ref,
                    site_count=self.sites,files=self.files.copy(),changes_permissions=self.scope_change,changes_pairing=False,
                    optional_https=self.optional and (self.direction!='restore' or self.prior in access.OPTIONAL),grants_requested=False,
                    active_version=None,approved_sites_checked=False,requires_chrome_reload=True)


def run(folder,args):
    require(type(args.apply) is bool and args.apply==(args.reviewed is not None),'UPDATE_REVIEW_REQUIRED')
    if getattr(args,'backups',False):
        require(not args.apply and args.restore is None and args.resume is None,'CHOOSE_UPDATE_MODE')
        return backups(folder,optional=getattr(args,'optional_https',False))
    action=Change(folder,restore=args.restore,resume=args.resume,optional=getattr(args,'optional_https',False))
    return action.apply(args.reviewed) if args.apply else action.describe()
