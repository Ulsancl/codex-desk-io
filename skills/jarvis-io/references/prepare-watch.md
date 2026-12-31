# 기존 원표로 보고서를 준비할 때 한 번 자동 복구하기

기존에 확인한 수집 자료로 후속 질문을 만들고 [통합 작업](workflow.md)을 사용할 때 선택한다. 기본 동작은 별도 준비 실행기를 두지 않는다. 추가 실행기 시작 비용과 중단 후 재개 가능성을 비교해 선택한다.

## 적용 조건

- 사용자가 맡긴 작업의 로컬 사본과 정확한 입력 경로에만 적용한다. `capture`와 `questions`가 모두 있어야 한다. 사이트를 새로 여는 조사에는 적용하지 않는다.
- 계획 단계에서 `recover_prepare_once: true` 또는 CLI `--recover-prepare-once`를 선택한다. 검토 후 이 옵션을 추가하거나 빼면 범위가 달라진다. 문서를 입력하는 단계도 같은 옵션을 유지한다. 읽기 전용 `inspect`와 `verify`는 처음의 기록에서 옵션을 가져온다.
- `prepare` 요청이 살아 있고 그 요청이 시작한 준비 실행기만 비정상 종료됐을 때 작동한다. 확인한 위치와 원표, 질문이 같으면 상위 실행기에서 한 번 대조하고 준비를 이어간다. 다른 입력이나 실행기를 대신 선택하지 않는다. 별도의 상주 프로세스는 두지 않는다.
- 사용자 중단, Esc, 접근 제한, 명확한 거절과 일반 오류 응답, 기록을 확인하기 전의 종료에는 재시도하지 않는다. 중단된 본래 요청이 사라지면 [별도 재개 요청](catalog.md)이 필요하다. 이전 작업을 `resume-prepare`로 이어갈 때는 자동 복구를 다시 준비하지 않는다.

```powershell
$job = @('원래 조사.json','--capture','원표','--questions','후속 질문.json',
  '--app','excel','--app','word','--out','새 보고서')
$opt = @('--recover-prepare-once','--close-copy','--recover-app','1')
$scope = node jarvis.mjs workflow plan @job @opt | ConvertFrom-Json
$scope | Select-Object status, captured_dates, apps, options
```

검토한 원표와 범위가 맞을 때만 준비한다.

```powershell
$ready = node jarvis.mjs workflow prepare @job @opt --reviewed $scope.reviewed | ConvertFrom-Json
$ready.research.prepare_recovery
```

`prepared`는 조사 결과와 서식을 확인했다는 뜻이다. 편집기 입력 전에는 결과와 문구를 대조한다. 실제 앱에 기록하는 것은 별도 `reviewed`를 사용하는 다음 단계다. 문서 편집 담당의 [프로세스 인계](editor-handoff.md), [창이 잠시 바뀐 경우](office-pause.md), [실제 앱 종료](document-batch.md)와는 별도로 작동한다.

## 결과 읽기

`research.prepare_recovery`의 `attempted`로 재개 시도를, `recovered`로 검증 성공을 확인한다. `last_point`는 마지막으로 전달받은 지점이다. `elapsed_ms`는 감시를 시작하고 결과를 확인하기까지 측정한 시간이다. 준비 요청 전체 시간에 더하지 않는다. 중단된 경우 상위 결과의 `prepare_recovery`도 확인한다.

| 지점 | 확인된 단계 |
|---|---|
| `input` | 선택한 입력과 작업 폴더 |
| `payload` | 임시 서식의 검증값 |
| `partial` | 보고서의 일부 파일 |
| `draft` | 전체 임시 파일 대조 |
| `report` | 최종 보고서 폴더와 내용 |
| `complete` | 완료 기록까지 확인 |

`NO_VERIFIED_ANALYSIS_POINT`, `WORKER_RESULT_UNCERTAIN` 또는 `ANALYSIS_SCOPE_CHANGED`가 발생하면 자동 재개된 것으로 간주하지 않는다. 불확실한 파일을 지우거나 기록을 직접 바꾸지 않는다.
