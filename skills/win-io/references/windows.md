# 내장 Computer Use로 창 확인하기

`mcp__node_repl__js`에서 현재 Computer Use의 초기화 지침을 먼저 따른다. `@oai/sky`의 Windows API가 지원될 때만 [모듈](../scripts/window-io.mjs)을 쓴다. 다음 호출에서 `moduleURL`에 현재 설치된 이 스킬의 `scripts/window-io.mjs` 경로를 런타임이 지원하는 형식으로 지정한다.

```js
{
  const { createWinIO } = await import(moduleURL);
  globalThis.winIO = createWinIO(sky);
}
```

## 선택과 읽기

앱을 처음 찾을 때는 `sky.list_apps()`를, 열린 창을 찾을 때는 `sky.list_windows()`를 로컬에서 필터링한다. 확인한 앱 ID로 `q = {app}`을 구성한다. 여러 창이면 반환된 `id`나 정확한 `title`을 추가한다. 일치하는 창이 하나여야 한다.

- 창 객체가 바로 필요하면 `const {ref, window} = await winIO.lookup(q)`를 쓴다. 한 번 조회해 얻은 실제 창을 해당 호출 안에서만 사용한다. 창 객체는 출력하지 않는다.
- 내용을 읽는다면 `globalThis.hit = await winIO.inspect(q)`만 호출한다. 창을 선택하고 접근성 트리를 한 번 읽는다. `hit.view.tree`와 `hit.view.focus`에서 판단에 필요한 부분만 `nodeRepl.write`로 확인한다. 빈 트리는 정보가 없다는 증거가 아니다.
- 선택만 하려면 `winIO.select(q)`로 참조를 얻는다. 이후 `winIO.current(ref)`는 창을, `winIO.observe(ref)`는 상태를 새로 확인한다. 제목이 바뀌면 문서를 다시 확인하고 선택한다.
- 허용된 새 창이 필요하면 실행 전 `const after = await winIO.baseline()`을 기록한다. 허가된 기존 앱을 한 번 실행한 뒤 `winIO.select({app, after, timeout:4000})`으로 새 ID만 기다린다. 시간 초과나 실행 오류가 있어도 먼저 실제 창을 확인한다.

## 관찰과 입력을 분리하기

읽기만 할 때 조건이 여러 개면 `winIO.check`에 한 번에 전달한다. 예시는 앱에서 직접 관찰한 표기와 공백으로 바꾼다.

```js
const checks=await winIO.check(q,[
  {field:"line", prefix:"수량 ",equals:"수량 12"},
  {field:"selected_text",equals:"확인"}
]);
nodeRepl.write(JSON.stringify(checks));
```

`line`은 관찰한 행에서 들여쓰기까지 포함한 접두어로 하나를 찾고 전체 행이 정확히 같은지 검사한다. `focused_element`, `document_text`, `selected_text`, `selected_elements`는 해당 값 자체를 비교한다. 답은 순서대로 `match`, `mismatch`, `missing` 또는 `ambiguous`다. 뒤의 두 상태는 판단 보류이며 클릭이나 성공을 추측하지 않는다. 이 함수는 입력용 `ticket`을 발급하지 않는다.

입력이 필요하면 선택한 창을 활성화하고 새로 관찰한 뒤 멈춘다. 아래 `ref`는 앞서 얻은 참조다. 문서 편집은 관찰한 편집 영역을 한 번 클릭한 뒤 실제 포커스를 확인한다.

```js
await sky.activate_window({window:await winIO.current(ref)});
globalThis.view = await winIO.observe(ref);
```

필요한 행과 컨트롤을 직접 확인한 다음 호출에서 한 동작만 하고 즉시 다시 관찰한다. 모듈은 입력 인수만 준비한다.

- 접근성 버튼은 확인한 인덱스로 `await sky.click({window:await winIO.take(view.ticket), element_index:index})`를 쓴다.
- 입력은 `const window = await winIO.take(view.ticket, {focus:verifiedFocus, verify})` 직후 `await sky.type_text({window, text})`로 보낸다. 확인한 포커스 문자열과 대상 행·편집 칸이 맞을 때만 참인 동기 함수 `verify(tree, focus)`가 필요하다. 포커스가 불분명하면 입력하지 않는다. Enter와 제출은 분리한다.
- 좌표가 꼭 필요하고 해당 창의 캡처가 허용되면 관찰 시 `globalThis.view = await winIO.observe(ref, {text:false, screenshot:true})`를 쓴다. 자동 표시된 화면에서 영역과 위치를 확인한 뒤 `await sky.click(await winIO.point(view.ticket, {x, y, screenshotId}))`를 쓴다. `point`는 창과 영역 ID, 제공된 크기 내 좌표를 확인한다. 도중에 화면이 움직였다면 다시 관찰한다.

같은 호출에서 `globalThis.view = await winIO.observe(ref)`로 결과를 확인한다. 지연되면 `await winIO.waitFor(ref, tree => readField(tree) === expected, 3000)`처럼 목표 필드를 정확히 비교한다. 닫힘은 `await winIO.waitClosed(ref)`로 두 번 연속 목록에서 사라졌는지 확인한다.

같은 클라이언트의 작업은 순서대로 처리한다. `view.ticket`은 한 번만 쓴다. 새 작업이나 `winIO.invalidate()`는 앞선 관찰과 대기를 무효화한다. 이미 전달된 운영체제 호출은 취소되지 않는다. 입력이나 갱신에 실패하면 결과를 확인하기 전까지 재입력하지 않는다.
