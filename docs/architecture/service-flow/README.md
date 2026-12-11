# 서비스 흐름 지도

모듈, 공유 데이터 저장소, 외부 서비스 사이의 요청과 데이터 흐름을 한 장으로 그립니다. 각 흐름의 설명은 [아키텍처 개요](../overview.md#주요-흐름)에 있고, 이 문서는 그림과 노드별 실행 단위, 데이터, 코드 위치를 정리합니다.

![서비스 흐름 지도](service-flow.svg)

처음 받은 그림은 자리표시입니다. 모듈 경계와 데이터 흐름이 정해지면 [service-flow.d2](service-flow.d2)의 노드와 아래 노드 표를 실제 구조로 바꾸고 그림을 다시 만듭니다.

## 읽는 법

| 표시 | 뜻 |
| --- | --- |
| 사각형 | 모듈, 실행 단위, 외부 서비스 |
| 원통 | 공유 데이터 저장소 |
| 실선 화살표 | 데이터 쓰기·읽기 |
| 점선 화살표 | 요청이나 작업 접수 |

## 노드

| 노드 | 실행 | 읽기·쓰기 | 코드 |
| --- | --- | --- | --- |
| 사용자(교체 필요) | 시스템을 쓰는 사람이나 클라이언트 | 모듈 A에 요청 | 해당 없음 |
| 모듈 A(교체 필요) | 실행 명령이나 배포 단위 | 공유 저장소 쓰기, 모듈 B에 요청 | 진입점 경로 |
| 모듈 B(교체 필요) | 실행 명령이나 배포 단위 | 공유 저장소 읽기, 외부 서비스에 요청 | 진입점 경로 |
| 공유 저장소(교체 필요) | 데이터베이스나 큐 | 테이블이나 토픽 이름 | 스키마 경로 |
| 외부 서비스(교체 필요) | 연결된 외부 API | 호출하는 기능 | 클라이언트 코드 경로 |

## 지도에 넣지 않은 것

지도를 읽기 쉽게 하려고 뺀 운영 명령, 보조 데이터, 배포 절차를 적습니다.

## 고치는 방법

모듈 사이 흐름이나 공유 데이터 저장소가 바뀌면 [service-flow.d2](service-flow.d2)와 이 문서의 노드 표를 함께 고치고, 저장소 루트에서 그림을 다시 만듭니다.

```sh
bash .github/scripts/render-diagrams.sh
git -c core.quotePath=false status --short -- docs
```

스크립트는 `docs/` 아래의 모든 `.d2`를 같은 이름의 `.svg`로 다시 만듭니다. 다시 만든 뒤에는 위 `status` 명령으로 바뀐 파일을 확인합니다. SVG는 한 줄이 매우 길어서 `git diff`로 내용을 보지 않습니다. PR의 `Docs diagrams` 검사는 같은 스크립트로 그림을 다시 만들어 커밋한 SVG와 다르면 실패합니다.

### D2 설치

그림은 D2 v0.11.0으로 만듭니다. 버전이 다르면 같은 원본에서도 다른 SVG가 나오므로, 스크립트는 `d2 --version`이 `v0.11.0`이 아니면 그림을 만들지 않고 종료합니다. D2는 사람이 설치합니다.

공식 릴리스를 받아 sha256을 확인한 뒤 `bin/d2`를 `PATH`에 둡니다.

```sh
# macOS Apple Silicon
curl -fsSLo d2.tar.gz https://github.com/d2lang/d2/releases/download/v0.11.0/d2-v0.11.0-macos-arm64.tar.gz
echo "d36b9d028b62578224aae55c102a1919ef9dc77fb404723e488456aebafa676b  d2.tar.gz" | shasum -a 256 -c -

# macOS Intel
curl -fsSLo d2.tar.gz https://github.com/d2lang/d2/releases/download/v0.11.0/d2-v0.11.0-macos-amd64.tar.gz
echo "bc9c3629aa76873f99049e6e2b82302856b2f99f44db8ddeaec3bb4a11d9994b  d2.tar.gz" | shasum -a 256 -c -

# Linux x86-64
curl -fsSLo d2.tar.gz https://github.com/d2lang/d2/releases/download/v0.11.0/d2-v0.11.0-linux-amd64.tar.gz
echo "ea30b3d25ff70632f54f57d53970c8e782d50ae5448f3328897feea1fc280460  d2.tar.gz" | sha256sum -c -

tar -xzf d2.tar.gz
./d2-v0.11.0/bin/d2 --version
```

Homebrew의 `d2`도 `d2 --version`이 `v0.11.0`이면 사용할 수 있습니다.

### 규칙

- 이름이 `_`로 시작하는 `.d2`는 다른 원본이 가져다 쓰는 조각으로 보고 그림을 만들지 않습니다.
- 그림 기호는 이 폴더의 `icons/`에 SVG 파일로 두고 상대 경로로 씁니다. 외부 주소의 그림 기호는 그림을 만들 때 내려받아 SVG에 넣습니다. 그래서 그림을 만들 때 네트워크가 필요하고, 원격 파일이 바뀌면 같은 원본에서도 다른 SVG가 나옵니다.
- 원본 하나에는 그림 하나만 둡니다. `layers`, `scenarios`, `steps`를 쓰면 `<이름>.svg` 대신 `<이름>/` 폴더에 SVG 여러 개가 생겨, 문서의 그림 링크와 위 규칙이 맞지 않습니다.
- 원본 `.d2`를 지울 때는 같은 이름의 `.svg`도 함께 지웁니다.
- D2 버전을 올릴 때는 `git grep -n 'v0\.11\.0' -- ':!*.svg'`로 버전을 적은 곳을 모두 찾아 함께 고치고 모든 그림을 다시 만듭니다. [그림 검사 워크플로](../../../.github/workflows/docs-diagrams.yml), [렌더링 스크립트](../../../.github/scripts/render-diagrams.sh), [작업 지침](../../../AGENTS.md)의 서비스 흐름 지도 규칙, 이 문서의 설치 절차, `.d2` 머리 주석이 여기에 들어갑니다. sha256 값에는 버전 문자열이 없어 이 검색에 잡히지 않습니다. `git grep -n 'sha256sum -c\|shasum -a 256 -c'`로 찾아, 새 버전의 tarball을 받아 계산한 값으로 모두 바꿉니다.
- D2 v0.11.0의 macOS arm64 공식 빌드, Homebrew 빌드, Linux amd64 공식 빌드는 같은 원본으로 바이트까지 같은 SVG를 만드는 것을 확인했습니다.
