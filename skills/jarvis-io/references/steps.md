# 한 요청에 앱 한 개만 작성하기

연결 제한이 짧거나 앱 사이에 결과를 확인해야 할 때 사용한다. 기본값은 한 번의 문서 요청으로 선택한 앱 모두를 순서대로 작성하는 방식이다. 앱별 실행은 요청이 여러 번 필요하며 전체 시간은 늘 수 있다. 한 앱의 실행 시간까지 보장하지 않는다.

## 사용할 조건

- 두 개 이상의 앱과 순서를 먼저 정한다. 실제 입력 내용과 저장 경로를 검토한다. 확인을 마친 작업 사본만 정상적으로 닫는 `close_copy`가 허용돼야 한다.
- `checkpoint`는 현재 단계의 저장과 사본 닫기, 앞선 결과 재검증이 끝났다는 뜻이다. 남은 앱을 열지 않고 반환한다. `verified`가 나오고 최종 검증을 통과해야 전체 완료로 보고한다.
- 다른 앱을 시작하는 요청은 같은 원표, 입력 계획, 앱 순서와 출력 경로를 사용한다. 이미 검토한 범위를 벗어나지 않아야 한다. 앱 접근 승인이나 사이트 권한이 필요하면 멈춘다. 검토값 자체가 권한을 부여하지 않는다.
- 사용자가 전체 작업을 맡겼다면 승인된 범위에서 다음 단계가 남을 때마다 이어간다. 작업 중단이나 자료 변경이 없는데 사용자에게 매번 파일 열기나 앱 선택을 부탁할 필요는 없다.

## 조사부터 시작할 때

[한 폴더에서 조사와 저장](workflow.md)의 `study_workflow`에 처음부터 `close_copy: true`를 포함한다. `prepare` 후 입력할 문서와 근거를 검토한다. 응답의 `next_step`에는 정확한 앱 이름 `step_app`과 그 앱에만 사용할 `reviewed`가 있다.

1. `mode: "step"`을 사용한다. 원래 요청에서 `mode`와 `reviewed`를 교체하고 `next_step.step_app`을 `step_app`으로 넣는다. `next_step.reviewed`를 사용한다. 이전 요청의 전체 실행용 검토값은 한 앱의 검토값과 다르다.
2. `status: "checkpoint"`가 오면 `completed`, `positions`, `total`과 `progress`를 확인한다. 다음 앱에 해당하는 `next_step`을 사용한다. 이전에 저장한 위치를 새로 입력하지 않는다.
3. 마지막 앱 뒤에 `verified`가 오면 원래 입력 경로와 앱 목록으로 `verify`를 실행한다. 읽기 전용 요청에는 앱 닫기나 복구 옵션, 검토값, `step_app`을 붙이지 않는다.

새 연결에서는 같은 입력으로 `inspect`를 실행한다. `next_step`이 없으면 [진행 상태](progress.md)와 중단 사유를 먼저 확인한다. 사용자의 중지, 화면 전환이나 거절을 자동으로 재시도하지 않는다. 시작한 앱의 사본 상태를 알 수 없다면 검토 없이 새로운 사본을 열지 않는다.

### CLI 예제

아래는 Excel과 Word를 승인받은 경우의 예다. `조사.json`은 문서 준비가 포함된 [요청](research-set.md)이어야 한다. 각 검토값은 실제 직전 결과에서 확인한다. 일반적인 로컬 작업 예시는 다음과 같다.

```powershell
$cmd = 'skills/jarvis-io/scripts/jarvis.mjs'
$job = @('조사.json', '--out', '조사 결과', '--app', 'excel', '--app', 'word')
$opt = @('--close-copy', '--recover-app', '1')
node $cmd workflow plan @job @opt
node $cmd workflow prepare @job @opt --reviewed '조사 검토값'
node $cmd workflow step @job @opt --step-app excel --reviewed '첫 next_step의 검토값'
node $cmd workflow inspect @job
node $cmd workflow step @job @opt --step-app word --reviewed '다음 next_step의 검토값'
node $cmd workflow verify @job
```

## 문서 자료가 이미 준비된 경우

[앱 묶음](document-set.md)의 `document_set`에 `step_app`을 지정한다. 검토할 때와 실행할 때 같은 앱을 지정한다. 각 단계에서 새로 `plan`을 확인한 뒤 첫 번째 앱은 `create`, 이미 생성한 폴더의 다음 앱은 `resume`으로 요청한다. CLI에서는 `packet plan`과 `packet create` 또는 `packet resume` 모두에 같은 `--step-app 앱이름`을 붙인다. `packet verify`는 전체 결과만 확인한다.

- 한 단계가 끝났는데 응답을 잃었다면 먼저 `document_progress`를 확인한다. 같은 단계를 `resume`으로 다시 확인해도 다음 앱을 실행하지 않는다. 이미 더 뒤의 단계까지 진행했다면 오래된 요청은 중지한다.
- `STEP_OUT_OF_ORDER` 또는 `STEP_ALREADY_PASSED`는 저장 순서와 요청이 어긋난 경우다. `CLOSE_UNCONFIRMED`는 이전 작업 창이 정상적으로 닫혔다는 확인이 없는 경우다. `STEP_NOT_PRISTINE`이면 다음 사본 폴더의 상태를 검토한다. 파일이나 기록을 지워 조건을 맞추지 않는다.
- 앱 자체의 비정상 종료와 담당 프로세스 종료를 구분한다. 사용자가 요청한 경우에만 [인계 기능](editor-handoff.md)을 함께 지정한다. 요청을 분리해도 담당 프로세스 인계 기회는 묶음 전체에서 한 번이다. 호출이 끝나면 대기하는 도우미를 남기지 않는다.
