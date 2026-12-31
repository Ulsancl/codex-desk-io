"""One exact foreground application. Never enumerate, activate, launch or register it."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import unicodedata

from interaction import check
import native
from window_frame import APPS, require


# Existing profiles have stronger app-specific identity rules. Do not let a
# second spelling of the process opt out of those rules. These exclusions are
# defense in depth, not a classification of all sensitive applications.
RESERVED=frozenset(name for names in APPS.values() for name in names) | frozenset({
    'chrome.exe','chrome_proxy.exe','msedge.exe','msedgewebview2.exe','firefox.exe',
    'browser.exe','brave.exe','vivaldi.exe','opera.exe','iexplore.exe','chromium.exe',
    'codex.exe','chatgpt.exe','explorer.exe','systemsettings.exe','taskmgr.exe',
    'consent.exe','credentialuibroker.exe','logonui.exe','securityhealthsystray.exe',
    'sechealthui.exe','winlogon.exe','mmc.exe','regedit.exe','control.exe','runas.exe',
    'windowsterminal.exe','cmd.exe','conhost.exe','pwsh.exe','powershell.exe',
    'powershell_ise.exe','wscript.exe','cscript.exe','keepass.exe','keepassxc.exe',
    '1password.exe','bitwarden.exe','mstsc.exe','msrdc.exe','anydesk.exe','teamviewer.exe'
})
BLOCKED_CLASSES=('#32770','consolewindowclass','cascadia_hosting_window_class','virtualconsoleclass',
                 'applicationframewindow','mozillawindowclass','cabinetwclass','shell_traywnd',
                 'progman','workerw','credential dialog xaml host')
APP='scoped_window'


def validate(target):
    require(type(target) is dict and 'process' in target and
            ('title' in target or {'pid','hwnd'}<=target.keys()) and target.keys()<=
            {'process','title','hwnd','pid'},'EXACT_WINDOW_REQUIRED')
    process=target['process']
    require(type(process) is str and re.fullmatch(r'[\w][\w .()+-]{0,119}\.exe',process,re.I) and
            process.casefold() not in RESERVED,'USE_DEDICATED_TARGET')
    if 'title' in target:
        title=target['title']
        require(type(title) is str and 0<len(title)<=240 and title==title.strip() and
                not any(unicodedata.category(v) in ('Cc','Cf','Cs','Zl','Zp') for v in title),
                'EXACT_WINDOW_REQUIRED')
    for name in ('hwnd','pid'):
        if name in target:
            require(type(target[name]) is int and 0<target[name]<=0xffffffff,'EXACT_WINDOW_REQUIRED')


@dataclass(frozen=True)
class Identity:
    hwnd:int
    pid:int
    process:str
    kind:str
    digest:str


class Window(native.Desktop):
    """A request-local view of the native API. Share the session's Esc latch
    and all native guards. Never modify the global app profiles or session."""
    def __init__(self,desktop,identity):
        self._desktop=desktop
        self.identity=identity

    def __getattr__(self,name):
        return getattr(self._desktop,name)

    def check_owner(self,hwnd,pid,app,process,title,kind,expected):
        key=self.identity
        require(app==APP and hwnd==key.hwnd and self.active()==hwnd and
                pid==key.pid and process.casefold()==key.process and kind==key.kind and
                expected==key.digest==hashlib.sha256(title.encode('utf-8')).hexdigest(),
                'TARGET_CHANGED')
        return key.digest

    def dispatch(self,binding,action,activity):
        require(binding.target.app==APP and action.get('op') in ('click','type'),'SCENE_GUARD_REQUIRED')
        return super().dispatch(binding,action,activity)


def bind(desktop,target):
    validate(target)
    check(desktop)
    hwnd=desktop.active()
    require(hwnd and target.get('hwnd',hwnd)==hwnd,'TARGET_NOT_FOREGROUND')
    desktop.visible_root(hwnd)
    pid,process,kind=desktop.owner(hwnd)
    require(pid and pid==target.get('pid',pid) and
            process.casefold()==target['process'].casefold(),'TARGET_CHANGED')
    require(kind and kind.casefold() not in BLOCKED_CLASSES and
            not kind.casefold().startswith(('chrome_widgetwin','chrome_renderwidgethost')),
            'USE_DEDICATED_TARGET')
    # Only the already identified foreground window. Never return its caption.
    if 'title' in target:title=target['title']
    else:
        require(desktop.active()==hwnd and desktop.owner(hwnd)==(pid,process,kind),'TARGET_CHANGED')
        title=desktop.caption(hwnd)
    digest=hashlib.sha256(title.encode('utf-8')).hexdigest()
    win=Window(desktop,Identity(hwnd,pid,process.casefold(),kind,digest))
    b=native.exact_binding(win,hwnd,APP,digest)
    require(b.process_start and b.target.pid==pid and b.target.kind==kind and
            win.owner(b.focus)[0]==pid,'CONTROL_OWNER_CHANGED')
    return win,b
