# 탭 대상 검증 모듈

반복해서 대상을 검증할 때 현재 Chrome 도구의 JS 세션 안에 아래 함수를 한 번 정의한다. 외부 모듈이나 페이지 스크립트를 주입하지 않는다. 사용 중인 도구가 `tab.url`, `tab.title`과 아래 Playwright 메서드를 지원하는지 먼저 확인한다. URL은 관찰한 **정확한 주소**와 대조한다. 리디렉션, 화면 전환 또는 제목 변경 시 먼저 실제 도착 지점을 점검한다.

```js
class WebEvidenceError extends Error {
  constructor(message,status="changed"){super(message);this.status=status}
}
const bindWebIO = (() => {
  const tabs=new Map();
  const text=x=>typeof x==="string" && x.trim();
  const tidy=x=>x.replace(/\s+/g," ").trim();
  return async (tab,address,{expectedTitle,signal}={}) => {
    const key=tab.id ?? tab;
    signal?.throwIfAborted();
    if (tabs.get(key)?.busy) throw Error("Action in progress");
    const slot={rev:0,busy:false};
    tabs.set(key,slot);
    const live=n=>{
      signal?.throwIfAborted();
      if ((tab.id??tab)!==key || tabs.get(key)!==slot || n!==slot.rev) throw Error("Inspect again");
    };
    let title;
    try {
      if (!text(address) || !/^https?:\/\/[^/?#\s@]+(?:[/?#]|$)/i.test(address) ||
          /[\s\\]/.test(address) || await tab.url()!==address) throw new WebEvidenceError("Check destination");
      live(0);
      title=await tab.title();
      live(0);
      if (expectedTitle!==undefined && title!==expectedTitle) throw new WebEvidenceError("Page changed");
    } catch (error) {
      if (tabs.get(key)===slot) tabs.delete(key);
      throw error;
    }
    const check=async n=>{
      live(n);
      const [url,heading]=await Promise.all([tab.url(),tab.title()]);
      if (url!==address || heading!==title) throw new WebEvidenceError("Page changed");
      live(n);
    };
    const unique=async loc=>{
      if (await loc.count()!==1 || !await loc.isVisible()) throw Error("Check target");
    };
    const idle=()=>{
      live(slot.rev);
      if (slot.busy) throw Error("Action in progress");
      return slot.rev;
    };
    async function readMany(phrases,limit=120) {
      if (!Array.isArray(phrases) || !phrases.length || !phrases.every(text) ||
          !Number.isInteger(limit) || limit<1 || limit>500) throw Error("Check query");
      const n=idle(), queries=phrases.map(tidy);
      await check(n);
      const parts=[];
      const excerpt=async q=>{
        const loc=tab.playwright.getByText(q,{exact:false});
        await unique(loc);
        const value=tidy(await loc.innerText({timeout:3000}));
        const start=value.indexOf(q);
        if (start<0) throw Error("Visible wording changed");
        return Array.from(value.slice(start,start+2*limit)).slice(0,limit).join("");
      };
      for (let i=0;i<queries.length;i+=4) {
        if (i) await check(n);
        parts.push(...await Promise.all(queries.slice(i,i+4).map(excerpt)));
      }
      await check(n);
      return parts;
    }
    // Opt in only for one authorized, publicly readable article. No hidden state.
    async function passages(phrases,limit=120) {
      if (!Array.isArray(phrases)||!phrases.length||!phrases.every(text)||
          !Number.isInteger(limit)||limit<1||limit>500) throw Error("Check query");
      if (typeof tab.playwright.evaluate!=="function") {
        if (expectedTitle!==undefined) throw Error("Public DOM read unavailable");
        return readMany(phrases,limit);
      }
      const n=idle();
      const parts=await tab.playwright.evaluate(({address,title,queries,size})=>{
        // Some browsers display host/path as the tab title for plain text.
        // Only accept that exact rendering for a query-free public HTTPS .txt.
        const plain=document.title===""&&document.contentType==="text/plain"&&
          /^https:\/\/[^?#]+\.txt$/i.test(address)&&address==="https://"+title;
        if(document.URL!==address||(!plain&&document.title!==title)) return null;
        const body=document.body.innerText;
        return queries.map(q=>{
          const start=body.indexOf(q);
          if (start<0 || body.indexOf(q,start+1)>=0) return null;
          const tail=body.slice(start,start+size*2).split(/\r?\n/,1)[0];
          return Array.from(tail).slice(0,size).join("");
        });
      },{address,title,queries:phrases.map(tidy),size:limit});
      live(n);
      if (parts===null) throw new WebEvidenceError("Page changed");
      if (!Array.isArray(parts)||parts.length!==phrases.length||
          parts.some(p=>typeof p!=="string"||!p.length)) throw new WebEvidenceError("Check target","unresolved");
      await check(n);
      return parts;
    }
    async function numericRows({yearFrom,yearTo,columns,maxRows=250,public:allowed}={}) {
      if(allowed!==true||!/^https:\/\/[^?#]+\.txt$/i.test(address)||!text(expectedTitle)||
        !Number.isInteger(yearFrom)||!Number.isInteger(yearTo)||yearFrom<1000||yearFrom>yearTo||yearTo>9999||
        !Number.isInteger(maxRows)||maxRows<1||maxRows>1000||
        !Array.isArray(columns)||columns.length<1||columns.length>16||
        new Set(columns).size!==columns.length||Array.from(columns).some(i=>!Number.isInteger(i)||i<0||i>63))
        throw Error("Invalid public table selection");
      const indexes=[...columns];
      const n=idle();
      await check(n);
      const result=await tab.playwright.evaluate(({address,title,yearFrom,yearTo,columns,maxRows})=>{
        if(document.URL!==address||document.contentType!=="text/plain"||
           (document.title!==title&&!(document.title===""&&address==="https://"+title)))return null;
        const body=document.body.innerText;
        if(body.length>4194304)return {status:"limit"};
        const rows=[];
        for(const line of body.split("\n")){
          const match=/^\s*(\d{4})(?:\s|$)/.exec(line);
          if(!match||+match[1]<yearFrom||+match[1]>yearTo)continue;
          if(rows.length>=maxRows||line.length>8192)return {status:"limit"};
          const cells=line.trim().split(/\s+/);
          const row=columns.map(i=>cells[i]);
          if(!row.every(x=>typeof x==="string"&&x.length<=32&&/^[+-]?\d+(?:\.\d+)?$/.test(x)&&Number.isFinite(+x)))
            return {status:"unresolved"};
          rows.push(row);
        }
        return rows.length ? {rows} : {status:"unresolved"};
      },{address,title,yearFrom,yearTo,columns:indexes,maxRows});
      await check(n);
      if(!result)throw new WebEvidenceError("Page changed");
      if(!Array.isArray(result.rows))throw new WebEvidenceError("Check table",result.status);
      return result.rows;
    }
    const read=async(q,limit)=>(await readMany([q],limit))[0];
    // Only for a reversible, non-submitting button with an observed aria-pressed state.
    async function toggle(name,from,{simple=false}={}) {
      idle();
      if (!text(name)||typeof from!=="boolean") throw Error("Check toggle");
      const n=++slot.rev;
      const loc=tab.playwright.getByRole("button",{name,exact:true});
      const direct=simple===true && typeof tab.playwright.evaluate==="function";
      const probe=()=>tab.playwright.evaluate(({address,title,name})=>{
        if (document.URL!==address || document.title!==title) return null;
        const list=Array.from(document.querySelectorAll('button,[role="button"]')).filter(e=>
          (e.getAttribute("aria-label")||e.innerText||"").trim().replace(/\s+/g," ")===name);
        if (list.length!==1) return null;
        const e=list[0],box=e.getBoundingClientRect(),css=getComputedStyle(e);
        if (!e.isConnected || !box.width || !box.height || css.visibility!=="visible" ||
            css.display==="none" || css.opacity==="0" || css.pointerEvents==="none" ||
            e.matches(":disabled") || e.hasAttribute("aria-labelledby") || e.hasAttribute("form") ||
            e.closest("[aria-disabled=true],[hidden],[inert],form")) return null;
        return e.getAttribute("aria-pressed");
      },{address,title,name});
      const validate=async expected=>{
        if (direct) {
          const state=await probe();
          live(n);
          if (state!==String(expected)) throw Error("Check toggle");
          return;
        }
        await check(n);
        const [count,visible,enabled,pressed]=await Promise.all([
          loc.count(),loc.isVisible(),loc.isEnabled(),loc.getAttribute("aria-pressed")
        ]);
        live(n);
        if(count!==1 || !visible || !enabled || pressed!==String(expected))
          throw Error("Check toggle");
      };
      await validate(from);
      return async key=>{
        idle();live(n);
        slot.busy=true;
        try {
          if(key!=="Enter" && key!=="Space") throw Error("Check key");
          await validate(from);
          if(await tab.url()!==address) throw Error("Page changed");
          live(n);
          await loc.press(key,{timeout:3000});
          if (direct) {
            const state=await probe();
            live(n);
            return {verified:state===String(!from)};
          }
          await check(n);
          const pressed=await loc.getAttribute("aria-pressed");
          live(n);
          return {verified:pressed===String(!from)};
        } finally {slot.rev++;slot.busy=false}
      };
    }
    async function prepare(role,name,verify,parent,identify) {
      idle();
      const n=++slot.rev;
      if (![role,name].every(text)||typeof verify!=="function") throw Error("Missing target");
      if (identify!==undefined && typeof identify!=="function") throw Error("Missing record key");
      let scope=tab.playwright;
      if (parent!==undefined) {
        if (!text(parent?.role)||!text(parent?.name)) throw Error("Missing scope");
        scope=scope.getByRole(parent.role,{name:parent.name,exact:true});
      }
      const loc=scope.getByRole(role,{name,exact:true});
      let record;
      if (identify) {
        await check(n);
        record=await identify();
        if (!text(record)) throw Error("Missing record key");
      }
      const matches=async()=>!identify || await identify()===record;
      const inspect=async (commit=false)=>{
        await check(n);
        if (parent!==undefined) await unique(scope);
        await unique(loc);
        if (!await loc.isEnabled()) throw Error("Control disabled");
        if (await verify(loc,scope)!==true) throw Error("Context changed");
        await check(n);
        if (commit) {
          if (parent!==undefined) await unique(scope);
          if (await verify(loc,scope)!==true) throw Error("Context changed");
        }
        if (!await matches()) throw Error("Record changed");
        live(n);
      };
      await inspect();
      return async (action,value,after)=>{
        idle();
        live(n);
        slot.busy=true;
        try {
          if (after!==undefined && typeof after!=="function") throw Error("Check result condition");
          await inspect(true);
          live(n);
          if (action==="click" && value===undefined) await loc.click({timeout:3000});
          else if (action==="fill" && typeof value==="string" && !/[\r\n]/.test(value))
            await loc.fill(value,{timeout:3000});
          else if (action==="press" && text(value)) await loc.press(value,{timeout:3000});
          else throw Error("Check action");
          if (!after) return {verified:false};
          await check(n);
          const verified=await matches() && await after(loc,scope)===true;
          await check(n);
          const same=await matches();
          live(n);
          return {verified:verified && same};
        } finally { slot.rev++; slot.busy=false; }
      };
    }
    function invalidate() {slot.rev++;}
    function dispose() {
      invalidate();
      if (!slot.busy && tabs.get(key)===slot) tabs.delete(key);
    }
    return Object.freeze({read,readMany,passages,numericRows,toggle,prepare,invalidate,dispose});
  };
})();
```

## 읽기와 비교

- 같은 공개 문서에서 여러 문장을 발췌할 때만 `await pageIO.passages(phrases,80)`를 사용한다. 읽기 전용 DOM에서 화면 본문의 각 검색어를 한 번씩 찾고 해당 줄만 짧게 돌려준다. 전체 본문 접근이 허용되지 않았거나 로그인·개인 자료·표·여러 프레임·정확한 요소 범위가 필요하면 `readMany` 또는 특정 행의 로케이터를 사용한다. 중복·누락 시 범위를 좁혀 다시 관찰한다.
- 단순히 누른 상태를 뒤집는 공개 예제처럼 되돌릴 수 있고 제출·저장·계정 변경과 무관한 버튼에는 `const flip=await pageIO.toggle(buttonName,false)`로 표시 상태와 유일성을 확인한다. 다음 호출에서 화면에 명시된 키로 `await flip("Enter")`를 한 번만 실행한다. `verified`가 참이 아니면 변경을 가정하지 않는다. 다른 입력은 `prepare`의 검증 절차를 따른다.

- 도착지와 프로필을 확인한 후 `const pageIO=await bindWebIO(workTab,expectedURL)`을 실행한다. 새 페이지에 도착하면 주소를 직접 확인하고 다시 연결한다. 인증 정보가 붙은 주소를 출력하지 않는다.
- 화면에서 확인한 구절이 하나면 `await pageIO.read(phrase,80)`을 쓴다. 여러 개면 `await pageIO.readMany([firstPhrase,secondPhrase],80)`로 필요한 부분을 입력 순서대로 읽는다. 페이지 확인을 묶고 한 번에 네 개까지 읽는다. 하나라도 모호하거나 페이지가 바뀌면 묶음 전체를 폐기한다. 다른 탭은 각자 연결한다.
- 문구 발췌는 부분 일치로 시작한다. 금액이나 수량이 맞는지는 행과 필드를 좁히고 전체 값을 정확히 대조한다. 원문이나 개인정보가 불필요하면 일치 여부만 출력한다.

## 목록의 공용 저장 버튼

화면에서 한 항목을 선택한 뒤 공용 버튼을 눌러야 한다면 다섯 번째 인수에 `identify`를 넘긴다. 예를 들어 `await pageIO.prepare("button","저장",verify,undefined,identify)`로 준비한다. `identify`는 매번 **현재 화면**에서 선택된 행의 고유 번호 하나를 정확히 읽어 문자열로 반환해야 한다. 이전에 읽어 둔 값이나 항상 같은 첫 행을 반환하면 안 된다. `verify`에서도 그 번호가 사용자가 요청한 대상과 일치하는지 확인한다. 결과를 읽은 뒤 대상 번호가 바뀌면 성공 알림이 표시돼도 미확인으로 남긴다. 번호가 사라지는 정상 화면 전환은 새 화면에서 별도로 확인한다.

## 한 번 조작하고 검증하기

공개 페이지에서 표시 이름과 접근성 이름이 일치하고 저장·전송·계정 변경과 무관한 단순 `aria-pressed` 버튼은 `const flip=await pageIO.toggle(buttonName,false,{simple:true})`로 준비할 수 있다. 실제 초기값과 지원 키를 먼저 확인한다. 다음 호출에서 `await flip("Enter")`를 한 번만 실행한다. 양식, 복합 이름, 프레임에는 단축 절차를 사용하지 않는다.

- 같은 런타임에서 위 함수를 **한 번만** 정의한다. 같은 탭을 다시 연결하면 기존 준비가 취소된다. 해당 탭이 실행 중이면 작업이 끝날 때까지 기다리고, 화면에서 실제 결과를 확인한다. 다른 프로필의 핸들을 섞지 않는다.
- `const run=await pageIO.prepare(role,name,verify)`로 준비한다. `verify(loc,scope)`는 여러 번 호출할 수 있는 **읽기 전용** 함수다. 화면에서 사용자가 선택한 고유값과 변경 전 상태를 대조하여 일치할 때만 참을 반환한다. 같은 이름의 버튼은 네 번째 인수로 `{role:"row",name:exactRowName}`을 추가해 범위를 한정한다. 행 이름에 실제 식별자가 들어 있어야 한다. 공용 저장 버튼은 현재 선택된 레코드와 계정, 수신자, 금액 등 해당 작업의 핵심 값을 별도로 확인한다. 구별이 안 되면 중단한다.
- 준비와 입력을 분리한다. 예를 들어 관찰한 버튼의 표시가 `aria-pressed`로 바뀌고 Space로 동작하는 예제라면 아래 두 코드를 각각 다른 호출에서 사용한다. 이름은 실제 화면에서 가져온다.

```js
const pressed=async loc=>loc.getAttribute("aria-pressed");
const toggle=await pageIO.prepare("button",buttonName,async loc=>await pressed(loc)==="false");
```

```js
const result=await toggle("press","Space",async loc=>await pressed(loc)==="true");
nodeRepl.write(result.verified);
```

- 실행 형식은 `run("click",undefined,after)`, `run("fill",text,after)` 또는 `run("press",key,after)`다. `after`는 같은 화면에서 기대한 결과가 보이는지 읽기만 한다. `verified:true`는 이 검사가 참일 때만 반환된다. `false`와 예외는 모두 미확인으로 처리한다. 동작 실패의 증거로 해석하거나 재제출하지 않는다.
- 페이지 이동이나 창 닫기가 목표라면 `after`를 생략하고 같은 호출에서 새 URL·도착지·결과 문구를 직접 확인한다. 값이 늦게 반영되면 표시 조건을 기다렸다가 읽기만 다시 한다. `fill`은 덮어쓰기가 허용된 단일 행에서만 쓰며 최종 제출은 별도로 검토한다.
- 사용자 개입·승인 대기 시 `pageIO.invalidate()`로 이전 준비를 폐기한다. 이미 전송된 동작은 취소되지 않는다. 작업이 끝나면 `pageIO.dispose()`로 연결 기록을 버린다. 이 함수는 탭을 닫지 않는다. 기존 탭 보호와 탭 정리는 [탭과 탐색](tabs.md)을 따른다.
