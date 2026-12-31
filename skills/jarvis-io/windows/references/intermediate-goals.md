# 중간 화면을 거쳐 목표에 도착하기

첫 화면과 마지막 화면이 같아도 중간에 특정 상태를 거쳐야 할 수 있다. `desktop_plan`의 `via`는 중간에 실제로 확인해야 하는 상태를 순서대로 지정한다. [기본 계획과 실행](desktop-goal.md)의 창, 사용자 승인, 한 번만 누르는 제한과 결과 재확인을 그대로 적용한다.

## 리본 탭을 확인하고 돌아오기

예를 들어 사용자가 Word 시험 문서에서 삽입 탭을 선택한 뒤 홈으로 돌아오라고 요청했다면 다음과 같이 구성한다. `file`과 `windowNumber`는 요청받은 문서명과 현재 창 번호다. 사용할 언어와 앱에서 두 탭 이름을 먼저 확인한다.

```js
{
  app: "word",
  document: file,
  hwnd: windowNumber,
  band: "top",
  selectors: [
    {id: "home", role: "tab_item", name_is: "홈"},
    {id: "insert", role: "tab_item", name_is: "삽입"}
  ],
  via: [{id: "visit", goal: {home: "clear", insert: "selected"}}],
  goal: {home: "selected", insert: "clear"},
  actions: [
    {id: "show", press: "insert",
     when: {home: "selected", insert: "clear"},
     expect: {home: "clear", insert: "selected"}},
    {id: "back", press: "home",
     when: {home: "clear", insert: "selected"},
     expect: {home: "selected", insert: "clear"}}
  ],
  max_steps: 2
}
```

이 예시는 탭의 선택 상태만 검사한다. 삽입 기능을 실행하거나 탭 아래의 도구를 전부 읽지는 않는다. 다른 문서 또는 여러 창을 오가는 요청에는 별도 계획을 세운다.

## 요청과 결과 확인

### 중간 상태의 실제 이미지

사용자가 허용한 중간 화면에서 어떤 항목이 선택됐는지 직접 볼 필요가 있다면 해당 `via` 항목에 `preview_controls` 배열을 넣는다. 예를 들어 위의 중간 조건에 `preview_controls: ["home", "insert"]`를 추가하면 삽입 탭이 보이는 시점의 두 탭 이미지를 받는다. 이 배열에는 그 단계의 `goal`에 이미 포함된 버튼·라디오 버튼·체크박스·탭의 식별자만 넣는다. 텍스트, 임의 좌표와 문서 본문은 사용할 수 없다.

한 단계에 최대 3개, 한 계획에 최대 6개다. `requested_previews`에 원하는 항목이 정확히 있는지 확인한다. 이미 충족된 요청은 `desktop_plan`이, 실제 조작이 필요한 요청은 `desktop_run`이 완료됐을 때 이미지를 받는다. 반환된 `preview_ids`의 `단계.항목` 순서로 이미지가 대응한다. 맨 처음 화면의 `preview: true` 옵션은 별개다.

제어기는 예상한 상태와 실제 위치가 유지되는지 확인하고, 연속해서 동일한 픽셀을 관찰한 범위만 반환한다. 대상이 바뀌거나 빈 영역만 보이면 중지한다. 중지한 요청에 부분 이미지를 첨부하지 않는다. 이전 화면을 `desktop_progress`로 다시 받을 수 없다. 진행 기록 파일에는 원본 이미지와 이름이 들어가지 않는다. 별도 보관이 필요하다면 사용자가 허용한 범위에서만 처리한다.

### 상태 확인

- `via`에는 순서대로 1~5개의 `id`와 `goal`을 지정한다. 같은 중간 상태를 중복하거나 최종 상태와 똑같이 지정할 수 없다. 모든 후보 동작의 `when`과 `expect` 조건을 명시한다. 자동 클릭 추론을 하지 않는다.
- 중간 목표는 관찰할 조건이다. 특정 클릭을 기계적으로 보장하지 않는다. 이미 삽입 탭이 열려 있으면 그 상태를 먼저 확인한 뒤 홈만 선택할 수 있다. 함께 충족한 여러 조건은 같은 화면에서 확인할 수 있다. 전환이 꼭 필요하면 서로 다른 상태를 명시한다.
- `via_ids`와 `predicted`, `allowed_actions`를 확인하고 같은 연결의 다음 호출에서 `desktop_run`에 `plan_id`만 보낸다. 실행 중 조건과 순서를 바꿀 수 없다. 전체 작업의 클릭은 최대 8회이고 각 조작 대상은 한 번만 누른다.
- `observed_via`의 `id`와 `after_clicks`는 해당 상태를 실제로 확인한 시점과 그때까지 전달한 클릭 수다. `0`이면 첫 클릭 전에 확인했다. 예상 경로와 관찰 기록은 구분한다. 최종 탭만 보이는 것으로 중간 단계를 추정하지 않는다.
- [실행 기록](desktop-progress.md)을 선택하면 중간 조건이 있는 요청은 파일에 필요한 단계 수와 확인한 순번만 추가한다. `observed_via_at_record`는 당시 확인한 개수다. `observed_via_now`는 순서상 다음 조건이 지금 보이는 경우까지 합한 개수다. 새 연결에서 `inspect`를 사용할 때 원래 `via`도 전달해야 한다. 조회로 추가 입력할 수 없다.
