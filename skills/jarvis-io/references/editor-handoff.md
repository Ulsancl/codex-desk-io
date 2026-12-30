# 입력 중 담당 프로세스가 끊긴 경우

사용자가 한 작업의 중단 복구를 원할 때만 적용한다. 세 가지 상황을 구별한다.

| 상황 | 선택 사항 | 확인하고 이어갈 범위 |
|---|---|---|
| Excel, Word 또는 메모장 앱이 비정상 종료됨 | `recover_app` | 같은 작업의 파일에서 이미 저장한 위치를 대조하고 새 창에서 남은 곳을 채운다. |
| 한 문서 완료 후 다음 앱을 열기 전에 담당 프로세스가 종료됨 | `recover_worker_once` | 앞 문서의 종료와 저장을 확인하고 다음 앱이 아직 열리지 않았을 때 한 번 재개한다. |
| 담당 프로세스가 종료됐지만 작업 사본은 아직 앞에 열려 있음 | `recover_editor_once` | 같은 창과 마지막 입력 확인 기록을 대조한다. 화면에 입력이 남았고 저장을 시작하지 않은 경우 한 번 저장하고 이어간다. |

세 번째 방식은 한 요청 안에서 살아 있는 상위 제어기와 순간적으로 확인한 정보에만 의존한다. 다른 세션에서 이전 창 번호를 지정하거나 진행 파일을 고쳐 활성화할 수 없다. 확인 정보는 5초 이내여야 한다. 재확인 중 시간 제한을 넘기거나 다른 창이 활성화되거나 직전 관측 이후 사용자 입력이 발생한 경우에는 이어받지 않는다. 정상 작업 중에는 이 제약을 추가로 적용하지 않는다. Esc, 권한 거절과 명시적 취소는 자동 재개하지 않는다.

## 문서 한 개

검토 단계부터 원본, 입력 계획, 새 결과 폴더와 복구 옵션을 고정한다. 예제는 3개 줄을 채운 뒤 작업 사본을 닫아도 되는 상황이다. 계획 확인에는 앱을 열지 않는다.

```powershell
$inputs = @('examples/batch-note.json','examples/batch-note-template.txt','--out','note-run','--recover-editor-once','--close-copy','--recover-app','1')
$review = node jarvis.mjs batch plan @inputs | ConvertFrom-Json
$review | Select-Object status, app, positions, recover_app, recover_editor_once
```

허용된 범위에서만 다음 단계를 실행한다.

```powershell
node jarvis.mjs batch create @inputs --reviewed $review.reviewed
node jarvis.mjs batch verify examples/batch-note.json examples/batch-note-template.txt --result note-run/result.txt
```

`document_batch`에서는 `mode: "plan"`일 때부터 `request`, `source`, `out`, `recover_editor_once: true`와 허용받은 `recover_app`, `close_copy`를 함께 보낸다. 이어서 같은 요청에 `mode: "create"`와 검토할 때 받은 `reviewed`를 넣는다. 경로는 절대 경로다. 시험용 클래식 메모장 사본 옵션과 동시에 사용할 수 없다.

## 여러 문서를 차례로 작성할 때

[여러 앱 묶음](document-set.md)의 새 작업 옵션에 `--recover-worker-once --recover-editor-once --close-copy`를 모두 지정한다. 같은 요청에 여러 앱을 선택할 때만 사용한다. `document_set`은 `recover_worker_once`, `recover_editor_once`, `close_copy` 세 값을 검토 단계부터 참으로 준다. 앞선 앱이 닫힌 시점과 편집 도중을 합쳐 담당 프로세스 복구 기회는 한 번이다. 별개의 앱 종료에 대한 `recover_app`은 요청한 경우에만 추가한다.

중단 시 이미 저장한 앱의 파일과 최종 기록, 지금 작성하던 창과 실제 내용, 다음 앱이 아직 시작되지 않았는지를 함께 확인한다. 응답이 불확실한 저장 요청을 다시 보내거나 다른 사본으로 입력을 옮기지 않는다. 상위 제어기까지 끊기거나 현재 상태를 확인할 수 없으면 별도 검토가 필요하다.

## 결과 읽기

- 한 문서의 `editor_handoff`, `live_retained`, `resumed_at`은 열린 편집창 인계 성공 여부와 다시 입력하지 않고 저장한 수, 해당 시점까지 확인한 개수를 나타낸다. 보존한 위치 수는 저장본 확인 뒤에만 반영한다.
- 여러 문서의 `retained`는 이번 요청에서 보존한 내용의 개수, `editor_history`는 이전 작업에서 확인한 인계 기록이다. `worker_restart_attempted`는 새 담당 프로세스를 띄우려 한 경우, `handoff_attempted`는 기존 창을 확인해 상위 제어기가 직접 이어받으려 한 경우다.
- 담당 프로세스가 살아 있고 앱만 종료됐을 때는 `interrupted`와 `interruptions`에서 저장되지 않은 입력을 구분한다. `confirmed_unsaved`는 입력 직후 앱에서 확인했으나 저장본에는 없던 수다. `unconfirmed`는 입력 시도가 기록됐지만 실제 전달 여부가 확인되지 않은 수다. 이전 기록에서 둘을 구분할 수 없으면 `prior_unclassified`로 보존한다.
- `NO_SAFE_EDITOR_POINT`, `LIVE_BINDING_EXPIRED`, `EDITOR_INTERACTION_CHANGED`에서 멈췄다면 새 창을 열거나 원문을 다시 보내기 전에 기존 작업과 사본을 확인한다. 진행 기록에는 창 포인터, 눌린 키, 클립보드나 실제 문장을 보관하지 않는다. 실제 사본과 사용자가 선택한 진단 로그는 따로 보호한다.
