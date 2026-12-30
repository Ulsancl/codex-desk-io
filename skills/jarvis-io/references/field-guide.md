# Codex 기본 연결과 파일 작업 복구

## 기본 Codex에서 Jarvis IO를 사용하는 방법

배포본을 설치하고 `node install.mjs --check`를 통과한 뒤 `node cli-profile.mjs --default-preview`로 해당 PC의 설치 경로와 기본 MCP 등록 블록을 확인한다. 이 명령은 설정을 쓰지 않는다. 기존 `--install`은 별도 CLI 프로필만 만든다.

- 공용 설정에 등록을 요청받았을 때만 [Codex MCP 설정 안내](https://developers.openai.com/codex/mcp/)에 따라 `config.toml`을 백업한다. 사용자 홈의 `.codex` 또는 지정한 `CODEX_HOME`에서 기존 `mcp_servers.jarvis_io` 항목이 없는지 확인한다. 표시된 블록만 추가한다. 기존 서버와 권한, 프로젝트 신뢰 설정은 유지한다. 기본 미리 보기의 도구 승인 모드는 모두 `prompt`다.
- `codex mcp get jarvis_io`로 활성 여부와 경로를 확인한다. 이미 열린 세션은 새 도구 목록을 바로 반영하지 않을 수 있다. 다른 작업을 종료하지 않고 새 세션에서 `health`와 `plan_goals`를 확인한다. 둘의 성공은 앱 사용 권한을 의미하지 않는다.
- `run_goals`는 절대 경로로 지정한 파일만 처리한다. 창 확인과 한 번의 입력은 기존 `locate`, `observe`, `act` 절차를 따른다. 창을 열거나 전환할 때는 [명시적 대상 지정](engine.md)을 사용한다.
- Chrome 확장은 별도 설치다. [자동 연결](automatic-chrome.md)에서는 사전에 승인한 공개 사이트의 표를 직접 가져온다. 수동으로 선택할 경우 [기존 전달 방법](chrome-bridge.md)을 사용한다. 설치 중에는 [Chrome 공식 안내](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world)를 따른다. 페이지 내용과 설치 권한은 별개다.

## 선택한 도표의 백분율 판독

다음 예제는 [미국 지질조사국의 도표](https://www.usgs.gov/media/images/distribution-water-and-above-earth)에서 크기 1336×1078인 원본 그림을 `chart.png`로 준비한 경우다. 배포본에는 그림과 개인 화면을 넣지 않았다. 크기나 여백이 다르면 원본을 눈으로 확인하고 범위를 다시 지정한다.

```powershell
node jarvis.mjs --ocr run examples/water-goals.json --input chart chart.png --input labels examples/water-percentages.json --out ./water-run --events
```

각 `crop`은 왼쪽, 위쪽, 너비, 높이 순이며 픽셀 단위다. 양수와 0을 포함해 100 이하의 백분율 한 개씩, 최대 24곳을 선택한다. 영역별 너비 8~400, 높이 8~120 픽셀을 지원한다. 글자와 기호만 담고 인접한 그림이나 다른 숫자는 제외한다. 한국어 Windows OCR과 Pillow가 필요하다.

서로 다른 크기와 명암에서 같은 숫자가 두 번 이상 나와야 하며, 한 번이라도 다른 유효 숫자가 나오면 `conflict`로 보류한다. OCR이 %를 `0/0`으로 인식한 경우 보조 후보로만 쓴다. 재검사 후에도 %를 한 번도 확인하지 못한 `check_unit`은 기본 모드에서 다음 작업으로 넘기지 않는다. `require_literal: false`는 단위를 직접 검토할 때만 쓴다. 표시값 비교는 숫자의 의미나 분모까지 확인하지 않는다.

## 비정상 종료 후 한 번만 복구

아래 내용은 `run`의 로컬 파일 처리에 적용한다. 실제 앱 입력과 저장은 [별도 절차](entry-once.md)를 따른다.

`node jarvis.mjs run 작업.json --input 원본별칭 원본파일 --out 새폴더 --recover-once --events`처럼 호출한다. 실제 별칭은 소문자 영문자로 시작한다. 실행 시간이 제한된 작업에서는 시도마다 제한 시간이 적용된다.

1. 복구를 허용한 새 로컬 파일 작업만 별도 일회 처리 프로세스에서 실행한다. 화면 조작, 앱 열기, 전환과 기존 폴더 재개에는 사용할 수 없다.
2. 결과를 반환하지 못한 처리 프로세스가 비정상 종료됐고, 첫 실행 기록에 검증된 단계가 하나 이상 남아 있어야 한다. Esc, Ctrl+C, 명시적 실패, 승인 거절과 검토 대기는 재시작 사유가 아니다.
3. 실행 계획, 바인딩과 입력이 일치하는지 확인한다. 읽기 작업은 다시 수행하고, 기존 문서는 다시 열어 검증한 뒤에만 재사용한다. 검증을 마친 파일이 없어졌거나 바뀌었다면 덮어쓰지 않는다.
4. `restarted`와 `attempt`, `total_ms`로 복구 실행 여부와 시간을 확인한다. 감시 프로세스까지 종료됐거나 PC가 재시작된 경우에는 자동으로 시작하지 않는다. 기존 [재개 절차](engine.md)를 사용한다.
