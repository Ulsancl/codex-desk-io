# 멈춘 문서가 어디까지 저장됐는지 확인하기

사용자가 지정한 작업의 원래 입력과 결과 폴더를 확인한다. `document_progress`와 `progress`는 로컬에서 진행 기록, 마지막으로 확인한 사본, 현재 필요한 파일과 결과물을 대조한다. Chrome이나 편집기를 열지 않고 파일을 채우거나 고치지 않는다. 이 검사로 앱 안에만 남은 내용이나 현재 창의 상태를 알 수는 없다.

## 실행

```powershell
node jarvis.mjs progress "빈 양식.xlsx" --request "셀 계획.json" --out "작업 폴더"
node jarvis.mjs progress "조사 자료" --out "여러 문서 폴더" --app excel --app word --app notepad
```

- 문서 한 개는 `source`에 원래 서식 경로, `request`에 입력 계획, `out`에 해당 `batch` 작업 폴더를 넣는다.
- 여러 앱을 묶은 작업은 `source`에 `study-목표ID` 폴더, `apps`에 원래 순서 그대로 앱 목록, `out`에 `packet` 결과 폴더를 넣는다.
- MCP `document_progress`는 절대 경로만 받는다. `request`와 `apps` 중 하나만 지정한다. 새 작업을 시작하거나 기존 폴더에 검증 파일을 생성하지 않는다.
- [조사와 문서가 한 작업인 경우](workflow.md)에는 `workflow inspect`를 쓴다. 문서 작성이 시작됐다면 `progress`가 함께 나온다. 원표와 저장본이 모두 필요한 최종 확인은 `workflow verify`를 쓴다.

## 기록을 해석할 때

`status: "inspected"`는 점검이 끝났다는 뜻이다. `complete`가 참인지 따로 확인한다. `matched_on_disk`에는 파일에서 확인된 위치가 들어간다. `recorded`에는 진행 기록에 반영된 위치가 들어간다. `unrecorded`는 파일까지 확인했지만 진행 기록에 반영되지 않은 수다. `remaining`은 아직 파일에서 확인하지 못한 수다. 이 수만으로 다시 입력할 곳을 정하지 않는다.

`documents`의 `attempted_through`는 전송 직전에 기록한 위치다. `observed_through`는 진행 기록에 남은 마지막 관측이며 실제 입력보다 늦을 수 있다. `first_unverified`는 입력 계획에서 1부터 센 순서다. 셀 주소나 문단 번호는 계획에서 확인한다. 도구는 문서 제목, 실제 문구, 시트 이름, 개인 폴더 경로를 응답에 싣지 않는다.

| 결과 | 해석과 처리 |
|---|---|
| `waiting` | 해당 앱의 차례가 오지 않았다. 앞선 작업 상태를 먼저 확인한다. |
| `opening_unconfirmed`, `inspect_editor` | 작업 사본이 열려 있는지와 변경 사항을 확인한다. 열려 있을 때 같은 사본을 또 열지 않는다. |
| `save_unconfirmed` | 저장 요청 기록은 있으나 새 내용이 파일에 반영되지 않았다. 저장을 다시 전송하지 않는다. |
| `saved_unrecorded` | 저장 요청과 일치하는 다음 구간 전체를 파일에서 확인했다. 진행 기록은 이전 지점에 있다. 허용된 재개 절차가 이 구간을 다시 검사한다. |
| `check_publication` | 입력 위치는 모두 확인했지만 최종 파일이나 완료 기록이 아직 확정되지 않았다. |
| `check_app_receipt`, `check_set_receipt` | 해당 앱 또는 전체 묶음의 완료 기록이 남아 있다. 임의로 기록 파일을 만들지 않는다. |
| `complete` | 지정한 최종 파일과 입력 계획이 일치한다. `formula_review_required`가 참이면 수식 검산이 추가로 필요하다. |
| `RUN_BUSY` | 실행기가 작업을 사용 중이다. 동시 입력이나 강제 잠금 해제를 하지 않는다. |
| `UNEXPECTED_DISK_CHANGE`, `PARTIAL_SAVE_REVIEW` 등 | 진행 기록과 다른 변경 또는 일부만 저장된 내용을 확인해야 한다. `verified_checkpoint`가 나와도 현재 사본 전체의 일치를 뜻하지 않는다. |

예를 들어 51개 위치 중 파일에 8셀을 저장한 직후 진행 기록을 갱신하지 못했다면 `recorded: 0`, `matched_on_disk: 8`, `remaining: 43`이 될 수 있다. 반대로 저장을 시작한 기록 없이 사본이 달라졌다면 `stopped`와 확인 가능한 직전 지점만 나온다. 기록을 수동 편집하지 않는다.

사용자의 중지와 권한 거절을 존중한다. 점검이 재개 권한을 부여하지 않는다. 재개할 수 있는 경우 [단일 작업](document-batch.md) 또는 [앱 묶음](document-set.md)의 같은 입력과 순서를 검토한다. 원본 폴더를 옮겼거나 결과 파일만 전달받았다면 [파일별 검산](check-results.md)을 확인한다.
