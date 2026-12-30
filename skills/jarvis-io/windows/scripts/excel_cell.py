"""Read-only checks on the focused, explicitly named Excel cell. No application lookup."""
from __future__ import annotations

import ntpath
import re
import time
import unicodedata

from interaction import check
from office_window import OfficeWindow
from window_frame import require

PROPERTIES=frozenset(('Hwnd','ActiveSheet','SelectedSheets','Count','Parent','FullName','ReadOnly',
                      'Visible','Name','ProtectContents','Selection','ActiveCell','CountLarge','MergeCells',
                      'Row','Column','HasFormula','EntireRow','EntireColumn','Hidden','Value2'))


def validate(options):
    from native import folder_name,document_name
    require(type(options) is dict and set(options)=={'folder','document','sheet','cell','empty'} and
            options['empty'] is True,'EXCEL_EMPTY_GUARD_REQUIRED')
    document_name('excel',options['document'])
    folder=folder_name('hwp',options['folder'])
    require(not re.search(r'[. ](?:\\|$)',folder),'BAD_WORKBOOK_FOLDER')
    sheet=options['sheet']
    require(type(sheet) is str and sheet.strip()==sheet and 1<=len(sheet)<=31 and
            not sheet.startswith("'") and not sheet.endswith("'") and
            not re.search(r'[:\\/*?\[\]]',sheet) and
            all(unicodedata.category(ch) not in ('Cc','Cf','Cs','Zl','Zp') for ch in sheet),
            'BAD_SHEET_NAME')
    addr=options['cell']
    m=re.fullmatch('([A-Z]{1,3})([1-9][0-9]{0,6})',addr) if type(addr) is str else None
    require(m,'BAD_CELL_ADDRESS')
    col=0
    for ch in m[1]:col=col*26+ord(ch)-64
    row=int(m[2])
    require(1<=row<=1048576 and 1<=col<=16384,'BAD_CELL_ADDRESS')
    return ntpath.join(folder,options['document']),sheet,row,col


class FocusedWindow(OfficeWindow):
    properties=PROPERTIES

    def empty(self,cell):
        # Explicitly authorized blankness check. Do not convert, print, copy
        # or retain the contents of a previously filled cell.
        with self._property(cell,'Value2') as v:return v.vt==0


def verify(win,binding,options,*,provider=FocusedWindow):
    path,sheet,row,col=validate(options)
    target=binding.target
    require(target.app=='excel' and target.kind=='XLMAIN' and binding.focus_class=='excel7',
            'EXCEL_GRID_FOCUS_REQUIRED')
    end=time.monotonic()+3
    def fresh():
        check(win)
        require(time.monotonic()<end,'EXCEL_CHECK_TIMEOUT')
        require(win.active()==target.hwnd and win.root(binding.focus,2)==target.hwnd and
                win.owner(binding.focus)[0]==target.pid,'EXCEL_SCOPE_CHANGED')
        require(win.binding(target.hwnd,'excel',target.title_digest)==binding,'TARGET_CHANGED')
    def verify_sheet(client,ws):
        require(client.scalar(ws,'Name')==sheet and client.scalar(ws,'Visible')==-1,
                'EXCEL_SHEET_CHANGED')
        with client.child(ws,'Parent') as book:
            require(ntpath.normcase(client.scalar(book,'FullName'))==ntpath.normcase(path),'EXCEL_WORKBOOK_CHANGED')
            require(client.scalar(book,'ReadOnly') is False and client.scalar(ws,'ProtectContents') is False,
                    'EXCEL_NOT_EDITABLE')
    def position(client,cell):
        require(client.scalar(cell,'Row')==row and client.scalar(cell,'Column')==col,
                'EXCEL_CELL_CHANGED')
    def spot(client):
        window=client.obj
        require(client.scalar(window,'Hwnd')&0xffffffff==target.hwnd,'EXCEL_SCOPE_CHANGED')
        with client.child(window,'SelectedSheets') as group:
            require(client.scalar(group,'Count')==1,'EXCEL_GROUPED_SHEETS')
        with client.child(window,'ActiveSheet') as ws:verify_sheet(client,ws)
        with client.child(window,'ActiveCell') as active:position(client,active)
    fresh()
    try:
        with provider(binding.focus) as client:
            spot(client)
            fresh()
            with client.child(client.obj,'Selection') as selected:
                require(client.scalar(selected,'CountLarge')==1 and client.scalar(selected,'MergeCells') is False,
                        'EXCEL_SINGLE_CELL_REQUIRED')
                position(client,selected)
                with client.child(selected,'Parent') as ws:verify_sheet(client,ws)
                for area in ('EntireRow','EntireColumn'):
                    with client.child(selected,area) as span:
                        require(client.scalar(span,'Hidden') is False,'HIDDEN_SELECTION')
                fresh()
                require(client.scalar(selected,'HasFormula') is False and client.empty(selected),
                        'EXCEL_CELL_OCCUPIED')
            spot(client)
            fresh()
    except OSError:raise ValueError('EXCEL_SELECTION_UNAVAILABLE') from None
    return True
