"""Replace selected XML text content while retaining untouched source bytes."""
from __future__ import annotations

import re
from xml.parsers import expat
from xml.sax.saxutils import escape

from local_files import MIB,require


def _end_of_tag(data,start):
    """Find an element boundary, accounting for quoted attributes."""
    quote=None
    for i in range(start,min(len(data),start+65536)):
        current=data[i]
        if quote is not None:
            if current==quote:quote=None
        elif current in (34,39):quote=current
        elif current==62:return i+1
    raise ValueError('TAG_TOO_LONG')


def update(data,root,changes,remove=(),*,word_spaces=False):
    """The parsed XML and Expat enumeration must identify exactly the same nodes."""
    require(len(data)<=8*MIB and b'\x00' not in data and b'<!DOCTYPE' not in data
            and b'<!ENTITY' not in data,'UNSUPPORTED_XML')
    drops=set(remove)
    require(not drops.intersection(changes),'OVERLAPPING_XML_EDITS')
    if not changes and not drops:return data
    targets=set(changes)|drops
    order=iter(root.iter())
    spans=[]
    stack=[]
    parser=expat.ParserCreate(namespace_separator='\x1f')
    def decl(version,encoding,standalone):
        require(encoding is None or encoding.upper()=='UTF-8','UTF8_XML_REQUIRED')
    def begin(name,attrs):
        node=next(order,None)
        expanded='{'+name.replace('\x1f','}',1) if '\x1f' in name else name
        require(node is not None and node.tag==expanded,'XML_ELEMENT_MISMATCH')
        stack.append((node,parser.CurrentByteIndex))
    def finish(name):
        node,start=stack.pop()
        if node not in targets:return
        end=parser.CurrentByteIndex
        open_end=_end_of_tag(data,start)
        empty=data[open_end-2:open_end]==b'/>'
        if node in drops:
            stop=open_end if empty else _end_of_tag(data,end)
            spans.append((start,stop,b''))
        else:
            require(not empty and not len(node) and open_end<=end and b'<' not in data[open_end:end],
                    'COMPLEX_TEXT_NODE')
            value=changes[node]
            encoded=escape(value).encode('utf8')
            if word_spaces and value and value!=value.strip():
                policy=node.get('{http://www.w3.org/XML/1998/namespace}space')
                require(policy in (None,'preserve'),'CHECK_SPACE_POLICY')
                if policy is None:
                    open_end-=1
                    encoded=b' xml:space="preserve">'+encoded
            spans.append((open_end,end,encoded))
    parser.XmlDeclHandler=decl
    parser.StartElementHandler=begin
    parser.EndElementHandler=finish
    try:parser.Parse(data,True)
    except expat.ExpatError:raise ValueError('INVALID_XML') from None
    require(len(spans)==len(targets) and next(order,None) is None and not stack,'XML_TARGET_MISMATCH')
    out=bytearray()
    cursor=0
    for start,end,replacement in sorted(spans):
        require(cursor<=start<=end<=len(data),'OVERLAPPING_XML_EDITS')
        out.extend(data[cursor:start])
        out.extend(replacement)
        cursor=end
    out.extend(data[cursor:])
    require(len(out)<=8*MIB,'RESULT_TOO_LARGE')
    return bytes(out)
