# Chrome 공개 표 자동 연결

승인받은 HTTPS 사이트에서 단순 표를 읽는 기능이다. 사용자가 지정한 PC에서만 실행한다. 요청한 주소 1~3개를 임시 탭으로 열고 각 페이지에서 지정한 표 하나를 확인한다. 로그인, 개인 페이지, 비공개 정보, 구매나 웹 입력에는 쓰지 않는다. 현재 브라우저의 쿠키가 사용될 수 있으므로 로그인할 필요가 없는 공개 주소만 선택한다.

## 한 번 설정하기

1. 신뢰하는 배포본의 `skills/jarvis-io/web/extension` 폴더를 `%LOCALAPPDATA%\JarvisIO\Chrome`에 둔다. `manifest.json`이 이 폴더 바로 아래 있어야 한다. 일반 스킬 설치는 기존 Chrome 설정이나 확장을 바꾸지 않는다.
2. [Chrome의 로컬 확장 설치 안내](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world)에 따라 사용할 프로필에 확장을 불러오고 표시된 ID를 확인한다. 한 폴더는 한 프로필에서만 사용한다. 기관 정책으로 제한되면 중단한다.
3. 사용자가 승인한 원본 사이트만 지정한다. 다음은 미국 지질조사국의 예다. `$id`에는 방금 확인한 32자 확장 ID를 넣는다. 이 명령은 앞서 준비한 로컬 확장의 파일을 수정하고 요청에 사용할 새 연결 키를 만든다. 기존 자동 연결 설정이 있었다면 이번에 지정한 사이트 목록으로 교체한다.

```powershell
node jarvis.mjs chrome pair --extension $id --site https://www.usgs.gov
```

4. Chrome 확장 관리에서 해당 확장을 새로고침한다. 사이트 권한과 버전을 확인한다. 이 과정은 사용자가 직접 처리한다. 설치 후에는 요청마다 팝업을 누르지 않아도 된다. 다른 사이트를 추가할 때만 필요한 모든 원본을 `--site`로 한 번씩 지정하고 다시 승인한다. 최대 8개다. 호스트 전체에 대한 읽기 권한이므로 필요한 곳만 선택한다.

키가 든 `jarvis-pair.json`은 설치한 PC에만 보관한다. 폴더를 통째로 복사하거나 Git에 올리지 않는다. 다른 컴퓨터에는 배포본을 설치하고 별도로 연결한다. 이전 판을 업데이트할 때는 먼저 확장 폴더를 보호된 곳에 백업하고 배포본의 팝업 파일들을 현재 폴더에 맞춘다. 경로와 프로필을 바꾸지 않는다. 연결을 중단하려면 Chrome에서 이 확장을 사용 중지한다.

## Codex에서 사용하기

등록과 브라우저의 실제 상태를 나눠 확인한다. `node jarvis.mjs chrome status`는 로컬 설정의 사이트 개수만 알려 주고 Chrome을 열지 않는다. `node jarvis.mjs chrome status --live --site https://www.usgs.gov`는 같은 PC에서 일시적인 연결 화면을 열어 현재 확장 버전과 해당 원본에 대한 권한만 물어본다. 접근할 사이트의 페이지나 기존 탭은 열지 않는다. 여러 `--site`를 지정하면 `granted`는 지정 순서와 같다. `ready`가 참이어도 표의 존재나 정확성은 따로 확인한다. 권한을 자동 요청하거나 추가하지 않는다. 이 검사에는 상태 확인을 지원하는 확장이 필요하다. 기존 판독은 되지만 `CHROME_WORKER_DISCONNECTED`가 나오면 확장 파일과 Chrome에 적용된 버전을 확인한다.

기본 연결의 `chrome_tables`는 기존 승인을 따른다. `tables`에는 `{"url":"https://www.usgs.gov/water-science-school/science/oceans-and-seas-and-water-cycle","index":1}`과 같은 항목을 넣고 `out`에는 새 폴더의 절대 경로를 지정한다. `timing: true`는 서버 처리 시간도 반환한다. 현재 세션에 도구가 없으면 사용자에게 허용된 통합 명령을 쓸 수 있다. 접근이 거절됐을 때는 다른 경로로 시도하지 않는다.

```powershell
node jarvis.mjs chrome read --table https://www.usgs.gov/water-science-school/science/oceans-and-seas-and-water-cycle 1 --out ./ocean-data
```

응답의 `connected`와 `verified`가 모두 참이고 주소, 행 수, 머리글, 단위가 기대한 것과 일치하는지 확인한다. 요청한 순서대로 `page-1.json`부터 저장한다. [통합 엔진](engine.md)의 `web` 목표에 연결하면 다른 표와 대조할 수 있다. 같은 내용이 반복돼도 독립된 출처라고 단정하지 않는다.

## 동작 범위

단위 대조와 문서 준비까지 필요하면 [조사 묶음](research-set.md)의 `research_set`을 사용한다. 실제 사이트 여러 곳을 묶는 요청은 해당 사이트 모두에 대한 활성 권한 응답이 필요하다. 파일에 표시된 사이트나 버전만으로 권한과 실행 여부를 단정하지 않는다.

같은 주소의 여러 표를 한 요청에 넣으면 v20 확장이 같은 임시 탭의 문서에서 함께 읽고 요청 순서대로 돌려준다. 머리글 전체를 굵게 표시하거나 제목 태그를 넣은 표는 `styled_header`, 첫 열에 행 이름이 있고 왼쪽 위 칸이 빈 표는 `blank_corner`로 기록한다. 빈 칸의 출력 이름은 `[row]`다. 마지막 행이 표 전체 너비의 링크 하나이고 숫자가 없으면 `reference_footer`로 기록하고 데이터에서 제외한다. 다른 병합 셀과 숨겨진 셀은 계속 보류한다. 머리글이 원자료의 실제 단위와 일치하는지 확인한다.

- Chrome이 짧은 로컬 연결 페이지를 열면 [외부 메시지 연결](https://developer.chrome.com/docs/extensions/reference/manifest/externally-connectable)을 통해 해당 확장과 통신한다. 임시 수신기는 요청 중에만 이 PC의 127.0.0.1에서 동작한다. 확장이 생성한 일회성 값과 이번 연결 주소를 이용해 양쪽에서 메시지를 확인한다. 연결 키는 페이지에 전달하지 않는다.
- 브라우저의 임시 탭에서 [승인한 사이트의 판독 코드](https://developer.chrome.com/docs/extensions/reference/api/scripting)를 실행한다. 기존 탭을 나열하지 않는다. 사용자가 선택했거나 다른 주소로 이동한 탭은 자동으로 닫지 않는다. 연결 중 다른 프로필로 바꾸거나 탭을 직접 전환하지 않는다.
- 주소에 쿼리, 조각 식별자, 포트 또는 인증 정보가 있으면 중단한다. 표 번호는 펼쳐진 표 중 1번부터 시작한다. 긴 표는 화면 밖에 있는 행까지 포함한다. 숨은 행, 병합 셀, 입력란과 접힌 본문은 처리하지 않는다. 이미지는 이 표 판독과 별개로 원본 픽셀을 확인한다.
- `CHROME_NO_RESPONSE`이면 연결한 프로필과 버전, 확장 활성 여부를 점검한다. `CHROME_WORKER_DISCONNECTED`이면 연결 키와 허용된 주소가 유지되는지 확인한다. `TABLE_OVERVIEW`는 접힌 본문, `TAB_CHANGED`는 탭 전환이나 이동을 나타낸다. 권한을 넓히거나 브라우저를 강제 재시작하지 않는다.
