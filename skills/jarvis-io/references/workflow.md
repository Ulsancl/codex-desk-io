# 한 폴더에서 조사하고 여러 문서 저장하기

연결 제한이 짧으면 [앱 한 개씩 작성하는 방법](steps.md)을 확인한다. 앱 하나를 작성한 뒤의 `checkpoint`와 전체 검증이 끝난 `verified`를 구분한다.

공개 표를 분석한 뒤 같은 근거를 Excel, Word, 메모장에 기록할 때 `study_workflow` 또는 CLI `workflow`를 쓴다. 처음 보는 표의 구조부터 확인해야 한다면 먼저 [원표 목록](catalog.md)을 만든다. 조사만 할 때는 [research](research-set.md), 이미 만들어진 보고서를 앱으로 옮길 때는 [packet](document-set.md)으로 충분하다.

## 먼저 확인할 두 가지

1. 조사할 주소와 표 번호, 비교 기준, 결과 폴더, 사용할 앱과 순서, 다시 열 수 있는 조건을 검토한다. `plan`은 파일이나 탭을 만들지 않는다.
2. `prepare`가 만든 `research/study-research/report.html`과 `evidence.json`, 선택 앱의 입력 계획과 빈 서식을 확인한다. 위치별 값, 단위, 표 안과 밖의 문단을 대조한다. `summary.review`에는 별도 해석이 필요한 항목이 들어 있다. `prepared`는 문서 작성 전 상태다.

두 단계의 `reviewed`는 서로 다르다. 검토한 파일, 경로, 앱 순서와 옵션이 그대로인지 대조하는 값이다. 사이트나 앱에 대한 허가를 주지 않는다. 사용자가 검토를 맡긴 범위에서만 진행한다. 승인 창, 권한 부족, 취소나 선택이 필요한 자료 차이가 남으면 그 단계에서 멈춘다.

## CLI 예시

배포 폴더 기준이다. `study` 형식 요청에 `prepare_documents: true`를 지정한다. 사용자가 허용한 공개 주소와 직접 확인할 지표로 요청을 작성한다. 표가 여러 사이트에 걸치면 모든 호스트에 대한 확장의 연결과 허가를 확인한 뒤에만 수집한다.

```powershell
$cmd = 'skills/jarvis-io/scripts/jarvis.mjs'
$job = @('조사.json', '--out', '새 조사 결과', '--app', 'excel', '--app', 'word', '--timing')
node $cmd workflow plan @job
```

아래 명령은 각 단계의 확인이 끝났을 때 하나씩 실행한다. 첫 번째 자리에는 `plan` 결과의 `reviewed`, 두 번째 자리에는 `prepare` 결과의 `reviewed`를 넣는다.

```powershell
node $cmd workflow prepare @job --reviewed '조사 검토값'
node $cmd workflow inspect @job
node $cmd workflow create @job --reviewed '문서 검토값'
node $cmd workflow verify @job
```

- **수집을 마친 원표가 있으면** `$job`에 `'--capture', '기존 원표 폴더', '--questions', '후속 질문.json'`을 추가한다. 이때 `조사.json`은 기존 `catalog` 또는 `study` 요청이다. [완료된 조사 확인](catalog.md)의 `index`를 실행하고 `question_binding`의 두 필드를 질문 파일에 복사한다. `prepare_documents: true`를 지정하고 필요하면 `captured_since`를 설정한다. `captured_dates`에 수집 당시 날짜가 표시되며 새로 조회한 표 수 `collected`는 0이다. 새 조사 결과는 원표 폴더 밖의 새 경로로 지정한다. 이때 Chrome은 열리지 않는다.
- **중단에 미리 대비할 때는** [기존 원표로 보고서 준비 시 한 번 자동 복구](prepare-watch.md)를 검토한다. 계획부터 `--recover-prepare-once`를 지정한다. 새 웹 조사에는 적용하지 않는다.
- **후속 분석 도중 실행기가 종료됐다면** 처음 검토한 범위로 `resume-prepare`를 요청한다. 승인한 기존 원표를 사용하는 경우에는 [보고서 일부 작성 후 복구](catalog.md)가 적용된다. `research.existing_files`와 `research.reused_templates`를 확인한다. 새 Chrome 조사나 앱 입력을 시작하지 않는다. 완료된 분석은 재검증만 한다.
- **메모장도 요청했다면** 처음부터 `--app notepad`를 추가한다. 선택한 앱만 열린다. 앱으로 넘기기 위한 세 가지 빈 서식은 조사 결과 안에 함께 있다. 메모장에 기존 개인 탭이 있을 수 있으므로 전체 프로세스를 종료하지 않는다.
- **재실행을 요청받았다면** `plan`과 `prepare`, `create`에 같은 옵션을 넣는다. `--recover-app 1`은 앱별 비정상 종료를 확인한 경우에만 한 번 다시 연다. `--close-copy`는 작업 사본만 닫는다. 앱이 둘 이상이며 사본을 닫을 때 `--recover-worker-once`와 [편집기 인계](editor-handoff.md)의 `--recover-editor-once`를 선택할 수 있다. 별도 요청이 없으면 네 옵션은 모두 꺼져 있다.
- `inspect`와 `verify`에는 검토값이나 복구·닫기 옵션을 붙이지 않는다. 같은 입력 경로와 앱 순서가 필요하다.

## MCP와 복구

`mode`와 절대 경로 `request`, `out`, 목록 `apps`를 지정한다. 기존 원표를 쓰면 `capture`와 `questions`를 함께 보낸다. CLI의 옵션은 `recover_app`, `close_copy`, `recover_worker_once`, `recover_editor_once`, `timing`이다. 검토값을 요구하는 요청에만 `reviewed`를 넣는다.

| 상태 | 확인한 다음 할 일 |
|---|---|
| 새 표를 수집하다가 연결이 끊김 | 권한과 열린 작업을 확인한다. 원래 `plan`을 다시 검토한 뒤 `resume-prepare`로 확정된 묶음을 재사용한다. 처리 중인 탭의 상태가 불분명하거나 수집 시한이 넘으면 자동으로 다시 요청하지 않는다. |
| 자료 준비 완료 후 대화가 바뀜 | `inspect`가 원표와 보고서, 입력 계획을 다시 검증한다. 문서 작업을 시작한 경우 [저장 지점](progress.md)이 `progress`에 나오고 전체 완료 기록이 있으면 문서 검증값과 대조한다. 최종 완료를 보고하기 전에는 `verify`로 검사한다. |
| 문서 입력 도중 중단 | 사용자 중지나 접근 거부가 해결된 경우에만 `inspect`로 다시 검토한다. 문서 검토값과 처음 사용한 옵션으로 `resume`한다. 수동 재개는 이전 프로세스 인계 기회를 다시 만들지 않는다. |
| 결과가 이미 있음 | `verify`는 원표와 문서의 위치별 값, 지원 수식, 결과 검증값을 함께 다시 확인한다. 기존 작업에 `create`를 반복하지 않는다. 완료 기록이 있는 작업의 `resume`도 읽기만 한다. |
| 원표나 서식, 결과가 바뀜 | 기록을 보존한다. 바뀐 파일을 자동으로 덮어쓰거나 검증 파일을 삭제하지 않는다. |

`documents/앱이름/result.*`가 최종 파일이다. `verified.json`은 검증값을 묶은 기록이다. 원본 작업 폴더는 이동하지 않고 보관한다. 옮긴 사본은 [별도 대조](check-results.md)를 사용한다. 결과가 일치해도 서로 다른 출처의 주장까지 모두 같다는 뜻은 아니다.

[시간 측정](timing.md)을 켜면 `phases_ms`에서 조사와 문서 입력, 앞뒤 검증을 구분할 수 있다. 한 MCP 연결에서 연속된 두 요청의 검토값이 일치하면 `timing.review_gap_ms`가 표시된다. 호출자 쪽 검토와 전송을 포함해 잰 간격이므로 사람의 승인 대기와 구분한다.
