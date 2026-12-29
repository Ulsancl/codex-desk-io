// Only the documented Sky observation APIs are used. No input, storage or hooks.
// A newer operation on a client cancels the previous one, including sleeping polls.
const clients = new WeakMap();
const lower = s => typeof s === "string" ? s.toLowerCase() : "";
const assert = (ok, message) => { if (!ok) throw new Error(message); };
const validId = n => Number.isSafeInteger(n) && n >= 0;
const same = (a,b) => a && b && validId(a.id) && a.id === b.id &&
  !!lower(a.app) && lower(a.app) === lower(b.app) && a.title === b.title;
function exact(args, keys) {
  assert(args && typeof args === "object" && !Array.isArray(args) &&
    Object.keys(args).every(k => keys.includes(k)), "Invalid option");
}
function deadline(ms) {
  assert(Number.isInteger(ms) && ms>=0 && ms<=15000, "Invalid timeout");
  return performance.now()+ms;
}
function sameSelection(entry,ax) {
  const selected=ax.selected_elements ?? [];
  return entry.selectedText===ax.selected_text && selected.length===entry.selected.length &&
    entry.selected.every((element,i)=>element===selected[i]);
}

// Compile literal expectations before doing any I/O. Prefixes identify whole
// lines in the observed format, including indentation. Never trim the values.
function planChecks(checks) {
  assert(Array.isArray(checks) && checks.length>0,"Checks required");
  const lines={}, fields=[];
  for (const item of checks) {
    const {field,prefix,equals}=item ?? {};
    exact(item,field==="line" ? ["field","prefix","equals"] : ["field","equals"]);
    assert(typeof equals==="string" && equals.trim(),"Exact value required");
    if (field==="line") {
      assert(typeof prefix==="string" && prefix.trim() && !/[\r\n]/.test(equals) &&
        equals.startsWith(prefix),"Exact line prefix required");
      // Shared prefixes (including indentation) are traversed once per row,
      // even if many different controls are checked together.
      let node=lines;
      for (let i=0;i<prefix.length;i++) {
        node.next ??= new Map();
        const code=prefix.charCodeAt(i);
        if (!node.next.has(code)) node.next.set(code,{});
        node=node.next.get(code);
      }
      fields.push({field,equals,slot:node.slot ??= {}});
    } else {
      assert(["focused_element","selected_text","selected_elements","document_text"].includes(field),
        "Unsupported accessibility field");
      fields.push({field,equals});
    }
  }
  return ax=>{
    if (lines.next && typeof ax?.tree==="string") {
      for (const line of ax.tree.split(/\r\n?|\n/)) {
        let node=lines;
        for (let i=0;i<line.length && node.next;i++) {
          node=node.next.get(line.charCodeAt(i));
          if (!node) break;
          if (node.slot) {
            if (node.slot.value!==undefined) node.slot.ambiguous=true;
            else node.slot.value=line;
          }
        }
      }
    }
    return Object.freeze(fields.map(({field,equals,slot})=>{
      if (slot?.ambiguous) return "ambiguous";
      let value=slot ? slot.value : ax?.[field];
      if (field==="selected_elements") {
        if (!Array.isArray(value)) return "missing";
        if (value.length>1) return "ambiguous";
        value=value[0];
      }
      if (typeof value!=="string" || !value.trim()) return "missing";
      return value===equals ? "match" : "mismatch";
    }));
  };
}

export function createWinIO(sky) {
  assert(sky && ["list_windows","get_window_state"].every(k =>
    typeof sky[k] === "function"), "Unsupported Windows client");
  const state=clients.get(sky) ?? {next:0, active:null, generations:new Map()};
  clients.set(sky,state);
  const baselines=new WeakSet(), bindings=new WeakMap();
  function invalidate() {
    state.active=null;
    state.wake?.();
    return ++state.next;
  }
  invalidate();
  function live(n) { assert(n===state.next,"Observation superseded"); }
  async function again(n,end,delay=200) {
    live(n);
    const left=end-performance.now();
    if (left<=0) return false;
    await new Promise(resolve=>{
      const wake=()=>{
        clearTimeout(timer);
        state.wake=null;
        resolve();
      };
      const timer=setTimeout(wake,Math.min(left,delay));
      state.wake=wake;
    });
    live(n);
    return true;
  }
  async function windows(n,pendingClose) {
    live(n);
    const all=await sky.list_windows();
    live(n);
    assert(Array.isArray(all),"Window inventory unavailable");
    const byId=new Map();
    for (const w of all) {
      assert(!/(?:^|[\\/:])LockApp\.exe$/i.test(w.app),"Desktop locked");
      byId.set(w.id,byId.has(w.id) ? null : w);
    }
    // A changed or reused ID invalidates every alias across this Sky client.
    // Weak references avoid retaining titles after callers release their refs.
    for (const [id,weak] of state.generations) {
      const window=byId.get(id);
      if (window===undefined && pendingClose===id) continue;
      if (!same(weak.deref(),window)) state.generations.delete(id);
    }
    return {all,byId};
  }
  async function baseline() {
    const n=invalidate();
    const ids=new Set((await windows(n)).byId.keys());
    live(n);
    const token=Object.freeze({has:id=>ids.has(id)});
    baselines.add(token);
    return token;
  }
  // Keep the real Window private when a lookup result is serialized.
  async function find(q,n) {
    exact(q,["app","id","title","after","timeout"]);
    const {app,id,title,after,timeout=0}=q;
    const appId=lower(app);
    assert(appId.trim(),"Exact application ID required");
    if ("id" in q) assert(validId(id),"Invalid window ID");
    if ("title" in q) assert(typeof title==="string","Invalid title");
    if ("after" in q) assert(baselines.has(after),"Invalid baseline");
    const end=deadline(timeout);
    do {
      const {all,byId}=await windows(n);
      live(n);
      let w;
      for (const candidate of all) {
        if ((id!==undefined && id!==candidate.id) || (title!==undefined && title!==candidate.title)
            || lower(candidate.app)!==appId || after?.has(candidate.id)) continue;
        assert(!w,"Ambiguous target");
        w=candidate;
      }
      if (w) {
        assert(validId(w.id) && (w.title===undefined || typeof w.title==="string"),"Invalid returned window");
        assert(byId.get(w.id)===w,"Ambiguous target");
        const ref=Object.freeze({id:w.id});
        let expected=state.generations.get(w.id)?.deref();
        if (!expected) {
          expected={id:w.id,app:w.app,title:w.title};
          state.generations.set(w.id,new WeakRef(expected));
        }
        bindings.set(ref,expected);
        return Object.freeze(Object.defineProperty({ref},"window",{value:w}));
      }
    } while(await again(n,end));
    throw new Error("Target not found");
  }
  function lookup(q) { return find(q,invalidate()); }
  async function select(q) {
    const n=invalidate(), {ref}=await find(q,n);
    live(n);
    return ref;
  }
  function binding(ref) {
    const expected=bindings.get(ref);
    assert(expected && state.generations.get(expected.id)?.deref()===expected,"Unknown or expired target");
    return expected;
  }
  // list_windows returns actionable Windows. No rehydration or handle cache.
  async function resolve(ref,n) {
    const expected=binding(ref);
    const candidate=(await windows(n)).byId.get(expected.id);
    live(n);
    assert(same(expected,candidate),"Window changed");
    return candidate;
  }
  function current(ref) { return resolve(ref,invalidate()); }
  async function capture(ref,n,text,screenshot,freshWindow) {
    const window=freshWindow ?? await resolve(ref,n);
    live(n);
    const expected=binding(ref);
    function confirmWindow(actual) {
      if (same(expected,actual)) return;
      state.generations.delete(expected.id);
      throw new Error("Window changed");
    }
    confirmWindow(window);
    const result=await sky.get_window_state({window,include_text:text,include_screenshot:screenshot});
    live(n);
    confirmWindow(result?.window);
    return result;
  }
  function mode(options) {
    exact(options,["screenshot","text"]);
    const {screenshot=false,text=true}=options;
    assert(typeof screenshot==="boolean" && typeof text==="boolean" && (text||screenshot),
      "Select text or screenshot");
    return {text,screenshot};
  }
  function viewOf(ref,result,{text,screenshot},n) {
    live(n);
    const ax=text ? result.accessibility : null;
    const focus=ax?.focused_element,tree=ax?.tree ?? "";
    const ticket=Object.freeze({id:ref.id});
    const images=screenshot ? (result.screenshots??[]).map(({id,width,height})=>({id,width,height})) : [];
    state.active={ticket,ref,focus,tree,selected:ax?.selected_elements?.slice() ?? [],
      selectedText:ax?.selected_text,document:ax?.document_text,images};
    const view={ticket,regions:Object.freeze(images.map(im=>im.id))};
    Object.defineProperties(view,{tree:{value:tree},focus:{value:focus}});
    return Object.freeze(view);
  }
  async function observe(ref,options={}) {
    const n=invalidate(), request=mode(options);
    const result=await capture(ref,n,request.text,request.screenshot);
    return viewOf(ref,result,request,n);
  }
  async function inspect(q,options={}) {
    const n=invalidate(), request=mode(options);
    const {ref,window}=await find(q,n);
    const result=await capture(ref,n,request.text,request.screenshot,window);
    return Object.freeze({ref,view:viewOf(ref,result,request,n)});
  }
  // Read only. No ticket, AX payload, or window handle survives the operation.
  async function check(target,checks) {
    const n=invalidate(), evaluate=planChecks(checks);
    const {ref,window}=bindings.has(target) ? {ref:target} : await find(target,n);
    const result=await capture(ref,n,true,false,window);
    live(n);
    const statuses=evaluate(result.accessibility);
    live(n);
    return statuses;
  }
  function consume(ticket) {
    const entry=state.active;
    assert(entry && ticket===entry.ticket && bindings.has(entry.ref),"Expired observation");
    return [entry,invalidate()];
  }
  // Accessibility and typing path. A fresh AX snapshot invalidates any pixels.
  async function take(ticket,options={}) {
    const [entry,n]=consume(ticket);
    exact(options,["focus","verify"]);
    assert(entry.tree.trim(),"No accessibility tree");
    const typing="focus" in options || "verify" in options;
    const {focus,verify}=options;
    if (typing) {
      assert(typeof focus==="string" && focus.trim() && focus===entry.focus,"Focus not verified");
      assert(typeof verify==="function" && verify(entry.tree,focus)===true,"Selection not verified");
    }
    const result=await capture(entry.ref,n,true,false);
    live(n);
    const ax=result.accessibility;
    assert(ax && ax.focused_element===entry.focus,"Focus changed");
    assert(ax.tree===entry.tree && sameSelection(entry,ax)
      && ax.document_text===entry.document,"Selection changed");
    if (typing) assert(verify(ax.tree,focus)===true,"Selection changed");
    live(n);
    return result.window;
  }
  // Pixel path. Never refresh the screenshot between inspection and the action.
  async function point(ticket,options) {
    const [entry,n]=consume(ticket);
    exact(options,["x","y","screenshotId"]);
    const {x,y,screenshotId}=options;
    const matches=entry.images.filter(im=>im.id===screenshotId);
    assert(typeof screenshotId==="string" && screenshotId && matches.length===1,
      "Choose the observed screenshot");
    const {width,height}=matches[0];
    assert(validId(x)&&validId(y)&&(width===undefined||x<width)&&(height===undefined||y<height),
      "Point outside screenshot");
    const window=await resolve(entry.ref,n);
    live(n);
    return {window,x,y,screenshotId};
  }
  async function waitFor(ref,predicate,timeout=3000) {
    const n=invalidate(),end=deadline(timeout);
    assert(typeof predicate==="function","Missing condition");
    do {
      const result=await capture(ref,n,true,false);
      live(n);
      const ax=result.accessibility;
      assert(ax?.tree?.trim(),"No accessibility tree");
      const ok=predicate(ax.tree,ax.focused_element);
      live(n);
      assert(typeof ok==="boolean","Boolean check required");
      if (ok) return true;
    } while(await again(n,end,250));
    return false;
  }
  async function waitClosed(ref,timeout=3000) {
    const n=invalidate(),end=deadline(timeout);
    const expected=binding(ref);
    let misses=0;
    do {
      const found=(await windows(n,expected.id)).byId.get(expected.id);
      live(n);
      assert(found!==null,"Ambiguous target");
      if (found) {
        assert(same(found,expected),"Window changed");
        misses=0;
      } else if (++misses===2) {
        state.generations.delete(expected.id);
        bindings.delete(ref);
        return true;
      }
    } while(await again(n,end));
    return false;
  }
  return Object.freeze({baseline,lookup,inspect,check,select,current,observe,take,point,waitFor,waitClosed,invalidate});
}
