# CLI 전용 Windows MCP

사용자가 이 연결을 선택했을 때 [독립 모드의 범위와 중단 조건](standalone.md)을 먼저 적용한다. 로컬 `jarvis_io` 서버에는 셸, 경로 임의 열기, 앱 실행, 창 전환, 브라우저 접근이나 원격 접속 도구가 없다. 실제 조작은 현재 PC의 전경 창 한 개를 대상으로 한다.

## 설치와 확인

1. 배포본의 `install.mjs`로 사용자 스킬을 설치하고 `node install.mjs --check`로 버전을 맞춘다. 기존 설치를 갱신할 때는 변경 사항을 확인하고 `node install.mjs --upgrade`를 쓴다. Windows x64, Python 3.12와 Pillow가 필요하다. OCR 의존성과 인식 언어는 별도로 준비한다.
2. 배포 폴더에서 `node cli-profile.mjs`로 내용을 먼저 본다. 기본 실행 파일은 `%LOCALAPPDATA%\JarvisIO\python-ocr\Scripts\python.exe`다. 새 환경이 없는 기존 설치에서는 `DeskIO\python-ocr-v5`의 실행 파일도 인식한다. 다른 신뢰할 수 있는 실행 파일은 미리보기·설치·검사에 모두 동일한 `--python "절대 경로"`를 지정한다.
3. 사용자가 프로필 등록을 요청했을 때만 `node cli-profile.mjs --install`을 실행한다. `CODEX_HOME` 아래에 `jarvis-io.config.toml`이 생긴다. 기본 위치는 `$HOME/.codex`다. 기본 설정과 기존 프로필은 덮어쓰지 않는다. 이전 버전으로 복구할 때는 이 프로필을 사용하지 않는다.
4. `node cli-profile.mjs --check`로 파일 일치를 확인한다. `codex --profile jarvis-io mcp get jarvis_io`로 등록을 확인하고 `codex --profile jarvis-io`로 연 세션에서 `health`를 호출한다. 등록, 통신, 실제 화면 접근은 각각 따로 확인한다. 프로필을 생략하면 이 설치본의 서버는 기본 목록에 추가되지 않는다.

[Codex 프로필](https://developers.openai.com/codex/config-advanced/)과 [MCP 설정](https://developers.openai.com/codex/mcp/)을 지원해야 한다. `health`는 화면을 읽지 않는다. `observe`와 `act`는 확인을 요청하는 설정이다. 승인이 필요할 때 멈춘다. 승인 전후로 입력이 감지되면 대상과 화면이 일치하는지 재검증한다. 승인을 생략하거나 포커스를 강제로 되찾지 않는다.

CLI 0.180.0에서 `codex exec`는 대화형 승인을 받을 수 없어 `observe`가 취소됐다. 승인할 수 있는 대화형 `codex --profile jarvis-io` 세션에서 작업한다. 승인 창에 표시된 도구와 대상이 요청과 같은지 확인한다. 프로젝트 신뢰나 훅을 묻는 별도 요청은 화면 열람 승인에 포함되지 않는다. 프로필에 CLI가 추가한 프로젝트 선택은 검사기가 수정하지 않는다.

## 문서 작업

우선 `health.applications`에서 해당 앱에 허용된 동작을 확인한다. 창 번호가 없으면 [`locate`](targets.md)에 앱과 확장자를 포함한 파일명을 전달한다. `folder_required`가 참이면 `locate`와 `observe`에 알고 있는 상위 폴더의 경로를 `folder`로 함께 전달한다. 선택한 파일이 정확히 하나일 때만 그 창 번호를 돌려준다. `locate`는 이전 입력용 확인 정보를 폐기하므로 `observe`와 `act` 사이에 호출하지 않는다.

읽기만 하고 글자·색·그림을 함께 확인할 때는 `observe`에 [`regions`와 `masks`](../../references/visual.md)를 지정한다. 한 화면에서 최대 12곳을 확인하고 필요한 결과만 돌려받는다. 이 경우 최상위 `preview`를 생략하고 입력은 준비하지 않는다.

- 대상을 확인하면 테두리와 상태 표시가 나타난다. 일반 마우스·키보드 입력이 있어도 작업을 유지한다. `act` 직전 전경이 달라졌거나 입력 중이면 최대 5초 범위에서 기다린다. 승인한 창과 현재 창, 문서, 편집 위치, 화면이 모두 일치하는 경우에만 원래 동작을 한 번 보낸다. `rechecks`는 재확인 횟수다.
- `needs_review`는 진행 상태를 보존하고 새 관찰로 현재 단계를 판단하라는 뜻이다. 사용자가 바꾼 내용을 덮어쓰거나 전달 여부가 불분명한 동작을 반복하지 않는다. 화면이 달라진 경우에는 사용자가 요청한 목표가 이미 달성됐는지도 먼저 살핀다.
- 작업 호출 중과 유효한 확인 정보가 남아 있는 동안 Esc를 감지하면 `ESC_STOPPED`로 중지한다. 키를 떼도 자동 재개하지 않는다. 사용자가 명시적으로 재개를 요청하면 새 `observe`에만 `resume_after_escape:true`를 넣는다. 이전 확인 정보는 쓸 수 없다. 이미 보낸 입력은 되돌릴 수 없으므로 새 화면으로 확인한다.

- 창을 열거나 승인을 받은 직후에는 이미 확인한 Windows 창 번호 `hwnd`와 `document`를 함께 지정한 `observe`에 `wait_for_target_ms`를 1~4000으로 설정할 수 있다. 대기 중 다른 창의 제목과 픽셀은 읽지 않는다. 대상이 전경에 오고 마우스 버튼과 보조키가 올라온 뒤 250ms 동안 입력이 없으면 앱·제목·포커스를 새로 검증하고 `waited_ms`를 반환한다. 기한 안에 전경이 되지 않으면 `TARGET_NOT_FOREGROUND`로 멈춘다. 창이 다시 바뀌거나 사용 중이면 읽기를 중단한다. 자동 창 전환이나 입력 재시도는 없다. `act`에서는 대기 옵션을 사용할 수 없다.
- 정확한 앱·경로·파일명·편집 위치와 저장 권한을 먼저 확인한다. `document`는 파일명만 비교한다. 같은 이름의 사본, 숨긴 확장자, 보호된 보기, 탭 변경, 저장되지 않은 새 문서 등으로 확정할 수 없으면 중단한다. 기존 파일을 바꿀 권한이 모호할 때는 원본에 입력하지 않는다.
- `observe`는 요청받은 문서가 전경에 있을 때만 호출한다. 읽기만 할 때는 `prepare`를 생략한다. 편집 영역에 보이는 텍스트나 이미지가 모델과 클라이언트 기록에 전달될 수 있다. 비밀 정보나 인증 입력에는 사용하지 않는다. 서버는 선택한 창을 메모리로 읽고 `editor_only`에서 편집 영역만 반환한다.

```json
{"app":"word","document":"연습.docx","editor_only":true,"preview":true,"prepare":true}
```

- `act`는 최신 `ticket`으로 한 동작만 처리한다. 아래 각 예시는 별개 호출이다. 확인 정보는 세션 메모리에서 최대 45초 동안만 유효하다. `prepare_next`는 변경된 화면을 반환할 때 다음 확인 정보를 함께 요청한다. 결과 이미지를 먼저 검토한다. 화면이 불명확하거나 새 확인 정보가 없으면 다시 관찰한다. 입력을 자동으로 반복하지 않는다.

```json
{"ticket":"직전 관찰에서 받은 값","action":{"op":"type","text":"입력 확인 583"},"preview":true,"prepare_next":true}
```

```json
{"ticket":"입력 결과 검토 후 받은 새 값","action":{"op":"save","document":"연습.docx"},"preview":true}
```

- Excel은 셀 편집 상태에서 `{"op":"commit_cell","document":"연습.xlsx"}`를 별도의 `action`으로 사용한다. Tab으로 확정된 셀과 이동한 선택을 검토한 뒤 저장한다. 메모장은 수정 표시로 제목이 바뀔 수 있다. 이때 새로 관찰해 이전 입력이 반영됐는지 본다.
- 편집 영역 모드에서 `act`는 `preview:true`만 사용한다. OCR 조건, 부분 자르기, 마우스 조작은 결합하지 않는다. OCR은 별도 `observe`로 확인할 수 있다. 화면 비교에서는 OS가 알려 준 얇은 입력 커서만 제외한다. Word의 1픽셀 폭 커서는 위치가 세로로 1픽셀 흔들릴 수 있어 같은 열과 높이를 검증한다.
- `dispatched`와 `SAVE_SENT_CHECK_FILE`은 저장 성공을 보장하지 않는다. `save`에는 `prepare_next`를 쓰지 않는다. 허용된 읽기 경로에서 정확한 파일을 다시 열어 기존 내용과 변경 위치를 확인한다. 파일 확인이 불가능하면 미검증으로 보고한다. 응답 유실, 부분 전달, 시간 초과, 확인 대화상자에는 추가 입력을 멈춘다. 취소는 이미 전달된 키를 되돌리지 못한다.
