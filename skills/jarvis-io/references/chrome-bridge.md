# Chrome의 표 한 개를 Jarvis IO로 전달하기

배포 폴더 `web/extension`에 독립 실행용 Manifest V3 소스가 있다. 기본 설치는 확장을 설치하거나 활성화하지 않는다. 브라우저·사이트 접근이 거부된 경우 이 방법으로 우회하지 않는다. 확장 설치와 로컬 주소 접근은 사용자가 별도로 허용해야 한다.

## 자료를 선택할 때

1. 허용된 공개 HTTPS 페이지에서 사용자가 확장 아이콘을 눌러 현재 탭을 선택한다. 확장이 요청하는 권한은 [activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab)과 [scripting](https://developer.chrome.com/docs/extensions/reference/api/scripting)이다. 자동 실행되는 스크립트와 전체 사이트 읽기 권한은 없다.
2. 보이는 표 번호와 그림 설명 포함 여부를 정하고 미리 본다. 현재 탭의 기본 프레임에서 단일 머리글을 갖는 단순한 표만 읽는다. 가로 32열, 본문 250행, 전체 1 MiB가 한도다. 병합 셀, 입력란, 쿼리와 조각 식별자가 있는 주소는 거절한다. 주소 형식만으로 공개 여부가 보장되지 않으므로 로그인 화면과 민감한 표에는 사용하지 않는다.
3. 웹 주소, 제목과 표, 선택한 그림 설명을 검토한다. 그림 설명은 이미지 픽셀을 판독한 결과와 구분한다. 실제 이미지는 허용된 별도 원본을 [scene 목표](engine.md)로 분석한다.
4. JSON으로 저장해 `web` 목표에 전달할 수 있다. 이 경로는 로컬 서버 권한을 요청하지 않는다. 예를 들어 `{"id":"source","kind":"web","page":"capture","url":"https://example.org/registration"}`을 지정하고 `--input capture jarvis-table.json`으로 파일을 연결한다. 예제 주소는 형식 설명용이다. 전달 자료는 웹 페이지의 진위나 최신성을 증명하지 않는다.

## 선택형 일회 수신

사용자가 로컬 연결을 허용한 경우 대화형 터미널에서 `node jarvis.mjs receive --extension 확장ID --url 정확한주소 --out 새파일.json`을 실행한다. 확장 ID는 설치한 본인의 32자 ID다. 수신기는 127.0.0.1의 임시 포트에서 최대 90초 동안 기다린다. 같은 PC의 확장에서만 일회 코드를 입력하고 검토한 자료를 전송한다. 코드는 대화, 화면 캡처나 로그에 남기지 않는다.

전송 버튼에서만 [로컬 주소 접근 권한](https://developer.chrome.com/docs/extensions/develop/concepts/network-requests)을 요청한다. Chrome 권한은 호스트 단위이며 브라우저에 남을 수 있다. 확장 코드는 입력한 포트의 고정 경로 `/table`로만 보낸다. 쿠키, 외부 전송과 리디렉션은 사용하지 않는다. 수신기는 요청 출처, 호스트, 일회 코드, 예상 URL과 표 모양을 확인한다. 수신 확인 후 파일을 배타적으로 생성하고 다시 읽어 대조한다. 터미널에서 저장 결과를 확인하고 응답이 불확실하면 재전송하지 않는다. 중단이나 거절이 발생하면 사용자의 결정을 기다린다.
