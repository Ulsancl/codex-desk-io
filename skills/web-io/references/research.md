# 여러 출처에서 사실 확인하기

## 검색 범위와 근거

1. 비교할 항목과 기준일·지역·버전·단위를 정한다. 일반 공개 검색은 허용된 검색 도구에서 독립적인 질문을 한 번에 조회한다. 원문 발행처를 먼저 찾고 빠진 항목만 추가로 검색한다. 특정 도구나 프로필이 지정된 경우 그 범위를 지킨다.
2. 검색 결과 요약은 후보를 찾는 데만 쓴다. 실제 원문에서 게시일·수정일·적용일을 구별하고 조건과 예외를 확인한다. 같은 보도자료를 인용한 기사는 한 근거로 센다. 출처가 충돌하면 최신 적용 문서와 이전 기준을 구분하고 해결되지 않은 부분은 명시한다.
3. 주장 옆에 검증한 원문 링크를 붙인다. 링크마다 어떤 문구가 근거인지 유지한다. 주소에 인증 정보가 있거나 공개 여부가 불명확하면 출력하지 않는다. 검색만으로 충분하면 Chrome을 열 필요가 없다.

## Chrome 공개 탭 비교

연도가 첫 열인 공개 공백 구분 숫자 표에서 열 이름과 자료 범위를 이미 확인했다면 `const io = await bindWebIO(tab, address, {expectedTitle: title})`로 연결한 뒤 `await io.numericRows({public:true, yearFrom:2015, yearTo:2025, columns:[0,1,2], maxRows:11})`을 쓴다. 열 번호는 0부터 시작한다. 반환값은 표기와 소수 자릿수를 보존한 문자열 배열이다. 추출 뒤 연도·월 키의 개수와 중복, 결측값 코드, 단위와 주석은 따로 대조한다. 형식 오류나 결과 수 초과 시 표 전체를 보류한다. 작업 후 `io.dispose()`로 연결을 해제한다.

공개 HTTPS 자료 중 쿼리가 없는 `.txt` 파일은 브라우저가 빈 문서 제목 대신 호스트와 경로를 탭 제목으로 표시할 수 있다. 실제 문서 형식이 `text/plain`이고 현재 주소, 탭 제목과 경로가 모두 일치할 때만 읽는다. 열 정렬에 공백이 쓰인 표는 줄과 열을 보존해서 처리하고 연도나 달을 키로 대조한다.

[탭과 탐색](tabs.md)에 따라 같은 프로필에서 사용자가 허용한 공개 원문과 실제 도착 주소·제목을 먼저 확인한다. 문서 전체의 화면 본문을 읽을 수 있고 도구가 읽기 전용 DOM 평가를 지원할 때만 아래 방법을 쓴다. 로그인 자료, 표, 프레임, 부분 열람은 해당 영역의 로케이터로 확인한다. 이미 허용된 로컬 원문의 위치 검색은 [오프라인 안내](research-simd.md)를 따른다.

같은 JS 세션에서 [대상 검증 모듈](guard.md)의 첫 코드 블록과 다음 함수를 각각 한 번만 정의한다. 이전 연결과 준비한 입력이 폐기되므로 다른 조작이 없는 탭만 지정한다. 외부 모듈, 페이지 내 요청, 탭 열기·닫기는 사용하지 않는다.

```js
const readSources=(()=>{
  let running=false;
  return async (sources,{parallel=3,limit=100}={})=>{
    if (running) throw Error("Research in progress");
    if (!Array.isArray(sources)||!sources.length||sources.length>12||
        !Number.isInteger(parallel)||parallel<1||parallel>4||
        !Number.isInteger(limit)||limit<1||limit>240) throw Error("Check research limits");
    // Snapshot the entire plan before the first browser call.
    const byTab=new Map(),addresses=new Map(),rows=[];
    for (const item of sources) {
      const {tab,address,title,phrases}=item??{};
      if (item?.public!==true||typeof tab?.playwright?.evaluate!=="function"||
          typeof tab.url!=="function"||typeof tab.title!=="function"||
          typeof address!=="string"||!/^https?:\/\/[^/?#\s@]+(?:[/?#]|$)/i.test(address)||
          /[\s\\]/.test(address)||typeof title!=="string"||!title.trim()||
          !Array.isArray(phrases)||!phrases.length||phrases.length>8)
        throw Error("Check authorized source");
      const key=tab.id??tab;
      const source=rows.length+1;
      if (!addresses.has(address)) addresses.set(address,source);
      if (!byTab.has(key)) byTab.set(key,{tab,address,title,key,queries:new Map()});
      const job=byTab.get(key);
      if (job.tab!==tab||job.address!==address||job.title!==title)
        throw Error("Conflicting tab");
      const indexes=[];
      for (const phrase of phrases) {
        if (typeof phrase!=="string"||!phrase.trim()||phrase.length>2*limit)
          throw Error("Check phrase");
        const q=phrase.trim().replace(/\s+/g," ");
        if (Array.from(q).length>limit) throw Error("Check phrase length");
        if (!job.queries.has(q)) job.queries.set(q,job.queries.size);
        indexes.push(job.queries.get(q));
      }
      if (job.queries.size>8) throw Error("Split source queries");
      rows.push({source,first:addresses.get(address),job,indexes});
    }
    const jobs=[...byTab.values()];
    let cursor=0,stopped=false,failure;
    const signal={throwIfAborted(){if (stopped) throw failure}};
    async function worker() {
      while (!stopped&&cursor<jobs.length) {
        const job=jobs[cursor++];
        let io;
        try {
          if ((job.tab.id??job.tab)!==job.key) throw Error("Inspect tab again");
          io=await bindWebIO(job.tab,job.address,{expectedTitle:job.title,signal});
          job.values=await io.passages([...job.queries.keys()],limit+1);
          job.observedAt=new Date().toISOString();
        } catch (error) {
          if (error instanceof WebEvidenceError) {
            job.status=error.status;
          } else if (!stopped) {
            stopped=true;
            failure=error;
          }
        } finally {io?.dispose()}
      }
    }
    running=true;
    try {
      await Promise.all(Array.from({length:Math.min(parallel,jobs.length)},worker));
      signal.throwIfAborted();
      const seen=new Map();
      return rows.map(({source,first,job,indexes})=>{
        const info={source,status:job.status??"ok"};
        if (first!==source) info.sameAddressAs=first;
        if (job.status) return info;
        const parts=indexes.map((index,i)=>{
          const chars=Array.from(job.values[index]);
          const part={text:chars.slice(0,limit).join(""),truncated:chars.length>limit};
          if (!part.truncated) {
            if (seen.has(part.text)) part.sameTextAs=seen.get(part.text);
            else seen.set(part.text,[source,i+1]);
          }
          return part;
        });
        return {...info,observedAt:job.observedAt,parts};
      });
    } finally {running=false}
  };
})();
```

```js
const sources=[
  {public:true,tab:noticeTab,address:noticeURL,title:noticeTitle,phrases:["신청 마감","대상"]},
  {public:true,tab:rulesTab,address:rulesURL,title:rulesTitle,phrases:["접수 기한"]}
];
const evidence=await readSources(sources,{parallel:2,limit:80});
nodeRepl.write(evidence.map(({source,status})=>({source,status})));
```

- 예시의 변수와 문구는 실제 확인한 값으로 바꾼다. `public:true`는 이미 확인한 열람 범위를 표시한다. 권한을 부여하지 않는다. 최대 12개 요청, 동시 1~4개 탭, 탭당 고유 문구 8개, 문구당 1~240자다. 같은 탭은 같은 핸들을 사용한다.
- `source`는 입력 순서대로 1부터 시작한다. `sources[source-1]`에서 출처를 찾고 `parts`에서 문구 순서대로 필요한 부분만 확인한다. `sameAddressAs`는 같은 주소가 처음 나온 번호, `sameTextAs`는 잘리지 않은 같은 발췌가 처음 나온 [출처 번호, 문구 번호]다. 내용이 같아도 문서 전체가 같은지는 따로 판단한다.
- `changed`는 주소·제목 변경, `unresolved`는 문구 누락·중복 등으로 탭 전체를 보류한 경우다. `truncated`가 참이면 조건이나 숫자 뒤가 잘렸을 수 있으므로 원문을 다시 확인한다. `observedAt`은 확인 완료 시각(UTC)이다. 여러 탭의 시점은 다를 수 있다. 같은 주소·제목에서 바뀌는 본문이나 시세는 전달 직전에 재확인한다.
- 권한 거절과 그 밖의 도구 오류는 묶음을 중단한다. 대기 중인 새 조회를 시작하지 않으며 이미 보낸 요청은 되돌리지 못한다. 오류 원문에 개인 정보가 없는지 확인하고 필요한 승인 절차를 따른다. 재시도나 다른 경로로 전환하지 않는다.
