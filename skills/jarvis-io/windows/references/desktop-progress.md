# 연결 중단 뒤 클릭 진행 상황 확인

같은 실행 도중 창만 바뀌었다면 [창 복귀 처리](desktop-goal.md)를 사용한다. 제어기 자체가 끝나거나 결과 응답을 받지 못할 수도 있으면 아래 절차로 진행 상황을 남길 수 있다. 이 기능은 한 창의 목표 기반 조작에만 적용된다. 문서 작성과 저장 내역은 [문서 진행 상황](../../references/progress.md)을 사용한다.

## 실행 전

1. 사용자가 허용한 로컬 작업 폴더에 기록을 남겨도 되는지 확인한다. `checkpoint`를 생략하면 진행 파일을 만들지 않는다. 사용할 경우 기존 폴더에 아직 없는 `desktop-state.json`의 절대 경로를 지정한다. 다른 기록을 덮어쓰지 않는다.
2. `desktop_plan`의 목표와 후보 동작 전체를 검토한다. 계획만 조회하면 파일이 만들어지지 않는다. `plan_id`와 `receipt_key`, 검토한 입력 조건을 해당 작업 안에서 보관한다. 확인 키를 공개 로그, 소스, 사용자 문서, 그림 또는 외부 서비스에 넣지 않는다. 계획이 없거나 목표가 이미 충족되면 두 번호 모두 발급되지 않는다.
3. 같은 연결에서 다음 호출로 `desktop_run`에 `plan_id`를 한 번만 전달한다. 실행할 때 기록 경로나 동작을 바꿀 수 없다. `checkpoint.writes`는 저장한 횟수, `checkpoint.ms`는 기록 시간, `checkpoint.available`은 기록 갱신 상태다.

`desktop-state.json`에는 동작 순번, 상태와 검사용 값이 들어간다. 키, 파일명, 좌표, 프로세스 번호, 컨트롤 이름, 문서 내용과 화면 이미지를 쓰지 않는다. 키와 기록을 함께 가진 사람은 검사용 값을 다시 계산할 수 있다. 같은 실행의 예전 파일로 바뀔 수도 있다. 과거 기록을 현재 화면의 증명이나 실행 권한으로 사용하지 않는다.

## 응답을 받지 못했을 때

[중간 목표](intermediate-goals.md)가 있으면 최종 화면뿐 아니라 저장할 때까지 확인한 중간 단계 수도 검토한다. 당시 화면과 지금 보이는 화면은 다를 수 있다.

새 연결에서도 `desktop_progress`를 호출할 수 있다. 아래 변수는 이 작업에서 직접 확보한 값이다. 첫 조회에는 화면이나 앱에 접근할 필요가 없다.

```js
const history = {checkpoint: approvedPath, receipt_key: proposal.receipt_key}
```

- `recorded_state`는 파일을 마지막으로 쓸 때의 `active`, `verified` 또는 `stopped`다. `active`는 제어기가 지금도 살아 있다는 뜻이 아니다. 원래 실행의 종료 여부부터 확인한다.
- `confirmed_steps`는 효과가 확인된 동작이다. 번호는 `allowed_actions`의 첫 항목부터 1, 2, 3 순이다. 예측 경로와 실제 진행 순번은 다를 수 있다.
- `pending_step`이 있으면 `pending_delivery`를 확인한다. `unknown`은 클릭 직전부터 전달 확인을 기록하기까지의 공백이다. `sent`는 전달 기록이 있지만 결과 확인을 기록하지 못한 경우다. 둘 다 다시 누르지 않는다.
- `completed_at_record`는 과거의 확인이다. `screen_checked`가 거짓이면 현재 화면에 관한 결론을 내리지 않는다. 파일이나 키를 잃었거나 내용이 손상된 경우에도 클릭하지 않았다고 추정할 수 없다.

## 현재 상태도 확인할 수 있는 경우

처음 계획에서 Word·Excel 리본의 `band: "top"`을 지정했다면 `inspect`에도 같은 조건을 넣는다. 다른 범위로 바꾼 요청은 거절한다.

원래 실행이 종료됐고 사용자가 같은 창 읽기를 허용했으면 `inspect`를 추가한다. 원래 앱, 문서명, 창 번호, 선택 조건과 목표, 후보 동작, 단계 및 안정화 제한을 그대로 사용한다. `preview`, `timing`, `checkpoint`와 `use_scan`은 `inspect` 안에 넣지 않는다. 최초에 `use_scan`을 사용했다면 각 선택 조건에 `within: proposal.checkpoint_within`을 적용한다. 이전 탐색 결과로 클릭할 수 없다.

```js
const live = {...history, inspect: {app, document, hwnd, selectors, goal, max_steps: 1}}
```

이 예시는 최초 검토에서 한 번의 탭 선택만 허용한 경우다. 실제로 전달했던 조건을 사용한다. 다른 창이거나 프로그램을 다시 열었거나 두 번 관찰한 상태가 다르면 중지한다. `stopped` 상태는 파일만 조회한다. Esc, 취소 또는 권한 거절을 자동으로 재개하지 않는다.

| `decision` | 의미 |
|---|---|
| `goal_observed` | 목표가 현재 화면에 나타난다. 누가 그 상태를 만들었는지 단정하지 않는다. |
| `remaining` | 확인한 동작과 전달 여부가 불명확한 동작을 제외하고 계산한 후보가 있다. |
| `unresolved` | 전달 기록이 불명확하고 기대한 효과도 확인되지 않는다. |
| `goal_changed` | 과거에 목표를 확인했으나 현재는 충족하지 않는다. |
| `no_route` | 확인할 수 있는 범위에서 안전한 다음 경로가 없다. |

이 조회는 창을 앞으로 가져오거나 클릭하지 않는다. `remaining_candidates`에는 순번만 반환한다. `needs_recheck`와 `pending_effect_observed`를 함께 확인한다. `replay_permitted`는 항상 거짓이다. 한 번만 쓸 수 있는 실행 번호는 발급하지 않는다. 다음 조작에는 사용자 요청에 포함된 범위에서 새 검토와 계획이 필요하다.
