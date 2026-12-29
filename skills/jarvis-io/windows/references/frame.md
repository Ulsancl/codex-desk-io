# 선택한 창을 한 번 읽기

[window_frame.py](../scripts/window_frame.py)는 명시적으로 허용된 Windows 창 한 개에만 [PrintWindow](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-printwindow)를 요청한다. 프로세스가 끝나면 연결도 끝난다. 화면 전체, 입력, 창 전환, 백그라운드 감시 기능은 제공하지 않는다.

## 적용 조건

읽을 부분이 정해져 있으면 `--crop`이나 [영역 판독](../../references/visual.md)을 사용한다. 창이 제공하는 원본은 전체 크기일 수 있다. 지정한 영역들을 감싸는 직사각형이 전체 면적의 절반 미만이면 그 부분의 픽셀부터 변환한다. 단색 영역은 창 전체가 비어 있는지 다시 확인한다. 결과 좌표, 개인정보 가리기와 빈 화면 검사는 동일하다. 입력을 준비하거나 보내는 단계는 부분 변환을 이용하지 않는다.

- 사용자가 이 별도 기술과 해당 창의 열람을 허용하고, 현재 환경의 지침과 권한이 이를 지원할 때만 사용한다. 요청된 작업의 접근 거부, 인증, 잠금 또는 보호 화면은 중단 사유다. 승인·보안 설정을 임의로 변경하지 않는다.
- 이미 승인한 창의 식별자가 Windows HWND인지 확인한다. 도구가 돌려준 불투명 ID를 추측하거나 여러 번호를 시도하지 않는다. 유일하게 선택한 창, 앱, 호스트와 제목을 먼저 대조한다. 기존 런타임의 창 객체는 옮기지 않는다.
- Windows 10/11과 Python 3.10 이상, Pillow가 필요하다. 허용된 [앱과 문서 형식](targets.md)을 확인한다. 계산기는 영문·한글 기본 제목과 호스트 클래스를 확인한다. 공유 호스트 이름만으로는 앱을 증명할 수 없어 먼저 앱 ID까지 확인해야 한다. 다른 앱은 전경 창이어야 하며 확인한 정확한 제목의 UTF-8 SHA-256을 `--title-sha256`으로 두 명령에 모두 전달한다. 제목이나 사용자 경로는 결과로 출력하지 않는다.
- 보호된 내용, 숨긴 창, 최소화, 빈 화면, 응답 없음 또는 대상 불일치가 있으면 중단한다. GPU 합성 앱의 일부 콘텐츠는 빠질 수 있다. 추측하지 않는다. 캡처가 지연되면 읽기 프로세스가 자체적으로 종료 코드 124로 끝날 수 있다.

## 한 장만 요청

아래 PowerShell에서 `$py`는 신뢰할 수 있는 Python 절대 경로, `$script`는 이 스킬의 `scripts/window_frame.py`, `$windowId`는 사용자가 지정한 계산기 HWND다. `$PID`는 PowerShell의 예약 변수이므로 다른 변수명을 쓴다.

```powershell
$identity = & $py -I -B -X utf8 $script identify --app calculator --hwnd $windowId
if ($LASTEXITCODE -ne 0) {throw 'Window identity unavailable'}
$ownerId = ($identity | ConvertFrom-Json).pid
$frame = & $py -I -B -X utf8 $script read --app calculator --hwnd $windowId --pid $ownerId
if ($LASTEXITCODE -ne 0) {throw 'No verified frame'}
```

프로세스 ID가 이미 확인되었으면 `read`만 실행한다. `read`는 캡처 전후 창 번호·PID·제목·클래스·경계·표시 상태를 검사한다. 필요한 영역이 알려진 경우에만 `--crop X Y WIDTH HEIGHT`를 쓴다. 좌표는 창 외곽 기준 실제 픽셀이다. 이 옵션은 창 전체를 메모리에 얻은 후 지정한 부분만 반환한다. 나머지 영역 자체를 읽을 권한이 없다면 사용하지 않는다.

## 읽은 결과를 보는 방법

- 반환 형식은 `{ms,size,png}`다. `ms`는 이미지 생성까지의 내부 경과 시간이다. 승인 대기, 프로세스 시작과 모델의 판독은 포함되지 않는다.
- 원시 Base64나 민감한 화면을 로그로 출력하지 않는다. 이미지 출력을 지원하는 호스트에서는 `read`의 표준 출력을 내부적으로 JSON으로 읽어 `image("data:image/png;base64,"+frame.png)`로 한 번만 전달한다. 출력 한도 초과, 잘린 JSON, 크기 불일치가 있으면 무효다. 영구 파일을 만들 필요가 없다.
- **판독 전용**이다. 이 이미지의 좌표나 ID를 `sky.click` 등에 쓰지 않는다. 실제 입력이 필요하면 [내장 창 확인](windows.md)의 최신 캡처 또는 현재 도구가 요구하는 준비 절차를 새로 수행한다. 권한 확인에 시간이 더 걸리는 환경에서는 내장 캡처 경로가 더 빠를 수 있다.
