"""Optional HTTPS extension variant. No host grant is installed by this module."""
from __future__ import annotations

from hashlib import sha256
from urllib.parse import urlsplit

from local_files import decode,encode,require
from page_bridge import public_url
from evidence import label

VERSION='23.1.0'
V23_BASE='23.0.0'
V22_VERSION='22.0.0'
PREVIOUS='21.0.0'
OPTIONAL=(PREVIOUS,V22_VERSION,V23_BASE,VERSION)
V21={
    'auto-worker.mjs':'6686d7963525d5e7dde37c019c4afe65a0680439b263e60824c58c90804f7977',
    'popup.mjs':'61735e0be8c3df9b48e36b5e67fd75befb840a983260fe013e8c8e95d7446d76',
    'selection.mjs':'3e3722d169d133392c35b20e8780044449adc1974b017916b8be88725aeaf503',
}
V22=V21|{'auto-worker.mjs':'b18eeb7bd5df077400526efb9edcf472c6dbc90b08880673342a90a38de25c1d'}
V23=V21|{'auto-worker.mjs':'238feefed11c5a06342a197b48e33a8116144fced4a8ceda00f4b1d3ad28706b'}
BASE='20.2.0'
ORIGIN='https://*/*'
FILES={
    'access.mjs':'9925b05266ab0f1b5ea9cec76b137e4cfb7ef053ff6ce9ad6a0f3b4d795beac9',
    'flow.mjs':'ed81aed23bcbef0aca81a26faa590bb335c1fde303f56eecfda200dc9740ba80',
    'interaction.mjs':'d3453190eaf96eb35f85ee383df020a5bebb867f217a428cc30b4d320a177743',
    'worker.mjs':'c4084fd971d7d8e9fa5343dab150c422c1f3eb83be072f1501f95b70a13c8483',
}


def manifest(raw,version):
    """Only the optional declaration changes. Existing required hosts stay exact."""
    obj=decode(raw)
    require(type(obj) is dict and type(obj.get('version')) is str,'CHECK_EXTENSION_ENCODING')
    # Preserve whitespace and line endings of the original for byte-exact
    # rollback, without storing a copy of the site list in the backup.
    old=encode(obj['version'])
    local=encode('http://127.0.0.1/*')
    extended=local+b','+encode(ORIGIN)
    before=extended if obj['version'] in OPTIONAL else local
    require(raw.count(old)==1 and raw.count(before)==1,'CHECK_EXTENSION_ENCODING')
    payload=raw.replace(old,encode(version)).replace(before,extended if version in OPTIONAL else local)
    obj['version']=version
    obj['optional_host_permissions']=['http://127.0.0.1/*']+([ORIGIN] if version in OPTIONAL else [])
    require(decode(payload)==obj,'CHECK_EXTENSION_ENCODING')
    return payload


def build(kit):
    """Compose only package-pinned modules. No page data or configuration is compiled."""
    import chrome_link as link
    parts={name:link.asset(link.WEB/'https'/name) for name in FILES}
    require({k:sha256(v).hexdigest() for k,v in parts.items()}==FILES,'UNRECOGNIZED_EXTENSION_PACKAGE')
    return kit|{
        'manifest.json':manifest(encode(decode(kit['manifest.json'])),VERSION),
        'popup.mjs':kit['popup.mjs']+b'\n'+parts['access.mjs']+b'\naccessPanel(document,chrome);\n',
        'auto-worker.mjs':b"import {readTable} from './selection.mjs';\n"+parts['worker.mjs']+b'\n'+parts['interaction.mjs']+b'\n'+parts['flow.mjs']+
                          b'\nregister(chrome,readTable);\n',
    }


def url(value):
    public_url(value)
    host=urlsplit(value).hostname
    require(not host.endswith(('.lan','.home','.corp','.localdomain','.arpa','.onion')),'PUBLIC_CITATION_REQUIRED')
    return value


def check_page(page,expected):
    require(type(page) is dict and set(page)=={'url','blocks','links','truncated'} and
            page['url']==url(expected) and type(page['truncated']) is bool,'WRONG_PAGE')
    blocks,links=page['blocks'],page['links']
    require(type(blocks) is list and type(links) is list and (blocks or links)
            and len(blocks)<=64 and len(links)<=24,'CHECK_PAGE')
    for item in blocks:
        require(type(item) is dict and set(item)=={'kind','text'} and
                item['kind'] in ('h1','h2','h3','h4','p','li','figcaption'),'CHECK_PAGE')
        label(item['text'],900)
    require(sum(len(v['text']) for v in blocks)<=12000,'CHECK_PAGE')
    for item in links:
        require(type(item) is dict and set(item)=={'text','url'},'CHECK_LINKS')
        label(item['text'],120)
        url(item['url'])
    require(len({v['url'] for v in links})==len(links) and len(encode(page))<=160000,'CHECK_PAGE')
    return page


def request(config,urls=None,*,cancelled=None):
    import chrome_link as link
    require(config.get('optional_https') is True,'OPTIONAL_EXTENSION_REQUIRED')
    op={'op':'access'} if urls is None else {'op':'pages','urls':urls}
    exchange=link.Exchange(config,op)
    result=link._exchange(exchange,12 if urls is None else 40,cancelled)
    require(exchange.authenticated and exchange.finished and result==exchange.result,'UNVERIFIED_RESPONSE')
    if urls is None:
        return dict(connected=True,version=result['version'],all_https_granted=result['https'],
                    source_pages_opened=0,registered_sites=len(config['sites']))
    return dict(connected=True,urls_checked=True,pages=result,untrusted_content=True,
                tabs=len(result),existing_tabs_read=False,automatic_link_following=False)
