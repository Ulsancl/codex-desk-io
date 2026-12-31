#!/usr/bin/env node
// Jarvis IO reports presence and tested capabilities separately. No UI or input.
import { existsSync } from 'node:fs';
import { execFile } from 'node:child_process';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { promisify } from 'node:util';
import { here,home,desktop,releaseVersion,resolvePython } from './runtime.mjs';
import { scanBytes } from './scan.mjs';

const execute=promisify(execFile);
const has=(dir,names)=>names.every(name=>existsSync(resolve(dir,name)));
const probe=String.raw`
import json,sys
ok=dict(python=sys.version_info>=(3,10),word=False,images=False,pdf=False,ocr=[])
try:
    import PIL
    ok['images']=True
except Exception:pass
if 'documents' in sys.argv:
    try:
        import docx,lxml
        ok['word']=ok['python']
    except Exception:pass
    try:
        import pypdfium2
        ok['pdf']=ok['python'] and ok['images']
    except Exception:pass
if 'ocr' in sys.argv:
    try:
        from winrt.windows.media.ocr import OcrEngine
        ok['ocr']=[lang.language_tag for lang in OcrEngine.available_recognizer_languages]
    except Exception:pass
print(json.dumps(ok))
`;

async function inspect(python,roles){
  if(!python)return {};
  try{
    const {stdout}=await execute(python,['-I','-B','-X','utf8','-c',probe,...roles],{
      encoding:'utf8',timeout:15000,windowsHide:true,shell:false,maxBuffer:16384});
    return JSON.parse(stdout);
  }catch{return {}}
}

export async function doctor({quick=false}={}){
  const {files,vision}=resolvePython();
  const base={
    node:process.version,name:'Jarvis IO',version:releaseVersion(),mode:quick?'files':'dependencies',
    skill:has(home,['SKILL.md']),modules:Object.fromEntries(['windows','web'].map(x=>[x,has(home,[x+'/GUIDE.md'])])),
    scan:scanBytes(Buffer.alloc(8192,10)).backend,
    text:has(here,['text.mjs']),svg:has(here,['draw.mjs']),
    picture:has(here,['picture.py'])&&has(desktop,['visual.py','markers.py','plot_read.py','ocr_batch.py']),
    officeRead:has(here,['office_read.py','hwpx_reader.py','pptx_reader.py','package_io.py',
      'hwp_binary.py','compound_storage.py','odf_reader.py']),
    officeCopy:has(here,['office_edit.py','xml_edits.py','docx_edit.py','hwpx_reader.py','pptx_reader.py','package_io.py']),
    publicTables:has(home,['web/scripts/public-table.mjs','web/scripts/series.mjs','web/scripts/section.mjs','scripts/evidence.py']),
    fileModules:{
      engine:has(here,['engine.py','goal_graph.py','run_state.py','state_write.py','run_tasks.py','desktop_goal.py','search_worker.mjs','percent_labels.py','recovery.py']),
      safeEntry:has(here,['entry_once.py','confirm.py','recovery.py'])&&has(desktop,['entry_readback.py','word_body.py']),
      documentBatch:has(here,['batch.py','batch_store.py','batch_state.py','batch_records.py','batch_formula.py','state_write.py','editor_watch.py','watch_channel.py'])&&has(desktop,['batch_window.py','office_opening.py','office_pause.py','batch_office.py','batch_note.py','word_instance.py','word_runs.py','word_revisions.py','excel_runs.py']),
      study:has(here,['study.py','source_groups.py','study_ratio.py','study_sum.py','study_report.py','study_templates.py','study_book.mjs','page_bridge.py','goal_graph.py']),
      research:has(here,['research.py','research_catalog.py','analysis_delivery.py','analysis_payload.py','study_index.py','study.py','study_report.py','chrome_link.py','page_bridge.py','run_state.py']),
      workflow:has(here,['workflow.py','study_index.py','source_groups.py','research.py','research_catalog.py','analysis_delivery.py','analysis_payload.py','analysis_watch.py','watch_channel.py','packet.py','packet_guard.py','document_progress.py']),
      offlineReview:has(here,['review_files.py','source_groups.py','print_compare.py','packet_guard.py','study_ratio.py','study_templates.py','batch_records.py','batch_formula.py']),
      phaseTiming:has(here,['phase_clock.py','batch.py','packet.py','research.py']),
      wordTables:has(here,['word_cells.py','batch_records.py','study_word_tables.py'])&&has(desktop,['word_grid.py','batch_office.py','word_runs.py','word_revisions.py']),
      documentSet:has(here,['packet.py','packet_guard.py','packet_steps.py','packet_watch.py','watch_channel.py','editor_watch.py','recovery.py','batch.py','batch_store.py','run_state.py','state_write.py']),
      chromeBridge:has(here,['page_bridge.py','chrome_link.py','connection_check.py','chrome_update.py','chrome_access.py','web_session.py','web_steps.py','web_grid.py','web_vision.py','web_symbol.py','chrome_trial.py'])&&has(home,['web/https/worker.mjs','web/https/interaction.mjs','web/https/flow.mjs','web/https/access.mjs','web/extension/auto-worker.mjs','web/auto/handoff.js','web/extension/manifest.json','web/extension/popup.mjs','web/extension/selection.mjs']),
      apps:has(here,['apps.mjs','runtime.mjs']),
      diff:has(here,['difference.mjs','difference_input.py','picture.py'])&&has(desktop,['changes.mjs']),
      find:has(here,['find.mjs','search_scope.py'])&&has(home,['web/scripts/research.mjs']),
      confirm:has(here,['confirm.py','local_files.py','package_io.py','read_cached.py','grid_check.py']),
      publicEvidence:has(home,['web/scripts/evidence-pack.mjs']),
      chart:has(here,['chart_check.py','pptx_reader.py','read_cached.py']),
      fill:has(here,['fill.py','office_edit.py','table_source.py']),
      tables:has(here,['tables.py','table_source.py','pdf_table.py','evidence.py','grid_check.py','read_cached.py',
                      'matrix_source.py','marker_map.py','local_files.py']),
      report:has(here,['report.py','report_model.py','report_book.mjs','report_word.py','report_check.py']),
      grid:has(here,['grid_check.py','read_cached.py'])&&has(desktop,['grid_digits.py','table_vision.py','label_ink.py']),
      pdf:has(here,['pdf_reader.py','print_compare.py']),word:has(here,['word.py']),sheet:has(here,['sheet.mjs'])
    },
    runtimeFound:{documents:Boolean(files),vision:Boolean(vision)},
    windowsUI:'not tested',chrome:'not tested',server:'not tested',
    nativeWindows:{files:has(desktop,['native.py','window_frame.py','local_ocr.py','native_api.py','drag.py','numerals.py',
      'paint_live.py','paint_repeat.py','paint_reference.py',
      'jarvis_mcp.py','interaction.py','effects.py','visual.py','region_delta.py','field_review.py','grid_digits.py',
      'table_vision.py','plot_read.py','caret_read.py','uia_point.py','controls.py','control_model.py','semantic_controls.py','control_map.py','control_reference.py','control_return.py','control_images.py','desktop_resume.py','desktop_target.py','scene_window.py','scene_field.py','desktop_scene.py','desktop_seek.py','desktop_table.py','office_visible.py','visible_structure.py','visible_revisions.py','visible_grid.py','row_cells.py','viewport_words.py','ribbon_scope.py','desktop_progress.py','control_ocr.py','desktop_control.py',
      'markers.py','ocr_batch.py','label_ink.py','frame_digest.py','freshness.py','request_metrics.py',
      'preview_tiles.py','excel_cell.py','office_window.py','caret_guard.py','document_focus.py']),input:'not tested'}
  };
  if(quick)return base;
  const both=files===vision;
  const first=inspect(files,both?['documents','ocr']:['documents']);
  const second=both?first:inspect(vision,['ocr']);
  const sheets=import('./sheet.mjs').then(m=>m.loadSheets())
    .then(x=>Boolean(x.Workbook&&x.SpreadsheetFile)).catch(()=>false);
  const [doc,native,xlsx]=await Promise.all([first,second,sheets]);
  base.docx=Boolean(base.fileModules.word&&doc.word);
  base.imagesInWord=Boolean(base.docx&&doc.images);
  base.xlsx=Boolean(xlsx&&base.fileModules.sheet);
  base.pdf=Boolean(doc.pdf&&base.fileModules.pdf);
  base.reports=Boolean(base.fileModules.report&&base.publicTables&&base.xlsx&&base.docx);
  base.nativeWindows.pillow=Boolean(native.images&&native.python);
  base.nativeWindows.ocrLanguages=native.ocr||[];
  base.grid=Boolean(base.fileModules.grid&&base.nativeWindows.pillow&&native.ocr?.length);
  base.windowFrame=process.platform==='win32'&&base.nativeWindows.pillow&&base.nativeWindows.files?
    'available, permission and live test required':'check Windows and Pillow';
  return base;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  try{
    const args=process.argv.slice(2);
    if(args.length>1||args.length&&args[0]!=='--quick')throw Error('BAD_OPTION');
    console.log(JSON.stringify(await doctor({quick:args[0]==='--quick'}),null,2));
  }catch{console.error('Check Jarvis IO installation and options.');process.exitCode=1}
}
