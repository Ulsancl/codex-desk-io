# 실행 중인 버전과 완성본 확인

## 연결 상태

현재 대화의 `health` 응답과 새로 시작하는 연결을 구분한다. 현재 대화가 보고한 버전이 예를 들어 19.0.0이면 배포 폴더에서 다음과 같이 비교한다. 대화의 응답을 받지 못했다면 `--observed-version`을 생략한다.

```powershell
node jarvis.mjs health --observed-version 19.0.0
node jarvis.mjs chrome status --diagnose
```

`connection: "fresh_stdio"`는 방금 새로 시작한 연결이다. `sessionComparison.reported`는 호출자가 보낸 값이다. `runtime_versions`는 응답하는 프로세스와 설치 경로에 있는 서버 코드의 버전을 각각 보여 준다. 예전 프로세스에는 이 항목이 없을 수 있다. 버전 차이만으로 접근 승인이나 앱 제어 성공을 주장하지 않는다. 다른 세션이나 사용자의 프로그램을 강제로 다시 시작하지 않는다.

Chrome의 `--diagnose`는 설치된 확장 폴더와 코드, 선택한 사이트 범위, 로컬 전달 설정이 맞는지 검사한다. 파일에 표시되는 `disk_version`, 배포본의 `packaged_version`, 실행 중인 확장의 응답 `running_version`을 구분한다. 설치된 파일이 일치해도 활성 권한은 확인되지 않았을 수 있다.

사용자가 Chrome 연결 확인을 요청한 경우에만 다음 단계를 사용한다. 로컬 연결 페이지를 잠시 열며 선택한 사이트 자체는 방문하지 않는다.

```powershell
node jarvis.mjs chrome status --diagnose --live --site https://www.usgs.gov
```

- `stage: "signed_status"`인 경우에만 현재 버전과 권한 응답을 확인한 것이다. `granted`는 요청한 순서다. `ready`가 거짓이면 권한을 자동으로 요청하거나 다른 경로로 접속하지 않는다.
- `challenge_without_verified_reply`는 연결 과정의 첫 메시지를 받았으나 확인된 최종 응답이 없다는 뜻이다. 확장이 비활성 상태인지, 이전 코드가 실행 중인지, 다른 문제가 있는지 이 신호만으로 확정할 수 없다. 사용자에게 연결한 Chrome 프로필과 확장 새로고침 상태를 확인해 달라고 알린다.
- `EXTENSION_FILES_DIFFER`는 배포 코드나 허용된 주소가 로컬 파일과 다르다는 뜻이다. 진단 명령은 설치·권한·브라우저 설정을 변경하지 않는다.

## 폴더를 옮긴 뒤의 읽기 전용 검산

`coverage.stage`에서 원표를 다시 읽었는지, 기존 근거만 검토했는지 확인한다. 원출처가 겹치지 않아야 하는 조사라면 [최소 근거 수 조건](source-coverage.md)을 참고한다.

Word에서 내보낸 PDF가 있으면 [출력본 대조](print-comparison.md)에서 지원하는 형식을 확인한다. `--word-pdf`는 Word 본문과 쪽 번호, `--reference-pdf`는 별도의 기준 출력까지 확인한다.

다른 폴더에 복사하거나 이름을 바꾼 자료는 `review_files` 또는 `review`로 확인한다. 조사를 실행한 원래 작업 폴더, 입력 계획, 승인 기록이나 앱 실행은 필요 없다. 원래 경로에 고정된 `resume`이나 `verify`의 범위를 바꾸지 않는다.

실행할 때는 `evidence.json`과 최소한 하나의 비교 대상을 지정한다. 모든 형식을 지정해야 하는 것은 아니다. 실제로 넣은 파일만 검증했음을 명시한다. 아래 파일 이름은 예시다.

```powershell
$items = @('evidence.json', '--tables', 'tables.json', '--report', 'report.html', '--excel', '결과.xlsx', '--word', '결과.docx', '--notepad', '결과.txt')
$checked = node jarvis.mjs review @items | ConvertFrom-Json
$checked | Select-Object status, files, source_tables, positions, receipt
```

최초 검증값 `receipt`를 신뢰할 수 있는 별도 위치에 보관한다. 이름이나 경로가 달라져도 각 파일의 역할과 바이트가 같으면 동일한 검증값이 나온다. 비교 시에는 이전에 보관한 값을 `--expected`로 지정한다. 검사 대상에서 방금 계산한 값을 기준으로 쓰지 않는다.

- `tables.json`은 출처 ID별 원표 JSON을 값으로 갖는 객체다. 원표가 개별 파일이면 `--tables` 대신 `--page all page-1.json --page lake page-2.json`처럼 자료 ID와 파일을 하나씩 지정한다. 근거에 포함된 출처를 모두 제공해야 원문 위치를 대조할 수 있다. 묶음 방식이 바뀌면 파일 구성이 달라져 이전 검증값과 일치하지 않는다.
- 자료 ID는 `evidence.json`의 `sources`에서 확인한다. 원표 없이 실행한 경우 `source_tables`는 0이다. 이때는 기록된 관측값과 계산, 지정한 결과물만 확인한다. 최신성이나 출처의 사실성은 별도로 확인한다.
- `receipt_matches`가 `null`이면 과거와 바이트 단위로 대조하지 않았다. `consistent: true`와 `FILE_BYTES_CHANGED`가 함께 나오면 확인한 값이 일치하더라도 저장 파일이나 구성에 변화가 있었다는 뜻이다. 예를 들어 줄바꿈 형식 또는 문서 메타데이터가 달라질 수 있다.
- 검산은 기준과 실제 텍스트, 숫자, 표의 출처와 지원하는 수식, Word 출처 링크를 대조한다. 화면 배치나 인쇄 결과를 별도로 검사하고 필요한 경우 원문의 변동 여부도 확인한다. 파일 해시만으로 출처나 작성자를 인증하지 않는다.

MCP `review_files`에는 `evidence`와 비교할 `excel`, `word`, `notepad`, `report`, `tables`를 필요한 만큼 지정한다. 개별 원표는 `pages`에 `id`, `path` 쌍을 넣은 배열로 제공한다. 모든 파일 경로는 절대 경로다. 선택 사항인 `expected`에는 기존 검증값만 넣는다. 이 작업은 읽기 전용이며 검증값은 앱 조작에 대한 승인이 될 수 없다.
