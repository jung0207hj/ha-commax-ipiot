# COMMAX IP Home IoT (Ruvie) — Home Assistant 커스텀 통합

코맥스 **IPHomeIoT(루비)** 클라우드 계정을 Home Assistant와 연동하는 비공식 커스텀 통합입니다.
IPHomeIoT 3.x 앱이 사용하는 클라우드 API(`biz.ruvie.co.kr:4000` OAuth 로그인 → `api.ruvie.co.kr:4100` 기기 조회·제어)를 사용해 월패드에 연결된 보일러·조명·환기·가스밸브·검침 센서를 제어·조회합니다.

- 도메인: `commax_ipiot`
- 통합 이름: **COMMAX IP Home IoT (Ruvie)**
- 현재 버전: `v0.1.1`

## 주요 기능

| 플랫폼 | 대상 | 기능 |
| --- | --- | --- |
| `climate` | 보일러 (`boiler` / `thermostat`) | 켜기(heat) / 끄기(off), 현재 온도, 목표 온도 5~40°C (1°C 단위) |
| `switch` | 조명·일반 스위치·대기전력 콘센트 (`light`, `switch`, `standbyPowerSwitch`) | on / off |
| `switch` | 가스밸브 (`lock`, `gasLock` / `gasValve`) | **잠금(끄기)만 가능** — 켜기(해제)는 안전상 거부 |
| `fan` | 환기시스템 (`fanSystem`) | 전원, 풍량(low / medium / high), 모드(auto / bypass / manual) |
| `sensor` | 검침·환경 (`electricMeter`, `gasMeter`, `waterMeter`, `warmMeter`, `heatMeter`, `airQuality10`, `airQuality2.5`, `co2`, `airTemperature`, `humidity`) | 읽기 전용 수치 |

- UI(Config Flow)에서 IPHomeIoT 앱의 아이디·비밀번호로 로그인하면 게이트웨이와 기기 목록을 자동으로 불러옵니다.
- 액세스 토큰이 만료되면(HTTP 401) 자동으로 다시 로그인한 뒤 1회 재시도합니다.
- 상태 갱신 주기(기본 30초, 10~600초)와 API 주소는 통합 옵션에서 바꿀 수 있습니다.
- 진단 데이터 다운로드 시 비밀번호·토큰은 `**REDACTED**`로 가려지고, 분류 결과와 기기 원본 JSON을 확인할 수 있습니다.

## 요구 사항

- Home Assistant (최근 버전, 2025.x 이상 권장)
- HACS (권장 설치 방법)
- IPHomeIoT 3.x 앱에 로그인되는 코맥스 계정과 단지 게이트웨이 연결

## HACS로 설치하기

1. Home Assistant 왼쪽 메뉴에서 **HACS**를 엽니다.
2. 오른쪽 위 **⋮ → 사용자 지정 저장소(Custom repositories)** 를 누릅니다.
3. 다음을 입력하고 **추가**합니다.

   | 항목 | 값 |
   | --- | --- |
   | 저장소(Repository) | `https://github.com/jung0207hj/ha-commax-ipiot` |
   | 유형(Category) | `Integration` |

4. HACS → **통합(Integrations)** 에서 `COMMAX IP Home IoT` 를 검색해 **다운로드**합니다.
5. Home Assistant를 **재시작**합니다.
6. **설정 → 기기 및 서비스 → 통합 추가(+)** → `COMMAX IP Home IoT (Ruvie)` 를 검색해 선택하고, IPHomeIoT 앱의 아이디와 비밀번호를 입력합니다.

### 수동 설치 (HACS 없이)

`custom_components/commax_ipiot` 폴더를 Home Assistant의 `<config>/custom_components/` 아래에 그대로 복사한 뒤 재시작합니다.
최종 경로가 `<config>/custom_components/commax_ipiot/__init__.py` 처럼 한 겹이어야 합니다(폴더가 두 겹이면 인식되지 않습니다).

자세한 설치·진단·문제 해결 방법은 [INSTALL_KO.md](INSTALL_KO.md)를 참고하세요.

## 주의 사항

- **비공식 통합입니다.** 코맥스 공식 제품이 아니며, 공개된 Ruvie 클라우드 API 명세([jaebong-human/commax-mcp](https://github.com/jaebong-human/commax-mcp))를 바탕으로 만든 개인용 커스텀 통합입니다. 클라우드 API는 예고 없이 바뀔 수 있습니다.
- **가스밸브는 잠금 전용입니다.** 안전을 위해 잠금(끄기)만 허용하며, 잠금 해제(켜기) 명령은 통합에서 거부합니다. 해제는 월패드나 공식 앱에서 직접 하세요.
- **진단 데이터에는 개인 정보가 들어 있을 수 있습니다.** 진단 데이터의 `devices_raw`에는 기기 이름·별명, 게이트웨이 번호 등이 포함됩니다. 공개 게시판에 올릴 때는 필요한 부분만 가려서 공유하세요(비밀번호·토큰은 자동으로 가려집니다).
- 비밀번호는 Home Assistant 설정 저장소(`config/.storage`)에만 저장되며 로그·오류 메시지·진단 파일에는 남지 않습니다.
- 이 통합은 30초마다 코맥스 클라우드 서버에 접속합니다. 트래픽을 아끼려면 옵션에서 60초 이상으로 늘려도 됩니다.
- 실제 기기 제어(보일러·조명·가스밸브)는 실제 집 설비에 영향을 줄 수 있으므로, 처음에는 조명이나 보일러 상태 확인부터 테스트하세요.

## 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| 통합 검색해도 안 나옴 | 폴더가 두 겹(`commax_ipiot/commax_ipiot`)은 아닌지, HA 재시작을 했는지, `manifest.json`이 `commax_ipiot` 폴더 바로 안에 있는지 |
| `invalid_auth` (아이디 또는 비밀번호 오류) | IPHomeIoT 3.x 앱에 로그인되는 계정인지 (코맥스 스마트홈 앱 계정과는 다름) |
| `cannot_connect` (서버 연결 실패) | HA의 인터넷 연결, 라우터·방화벽에서 4000·4100 포트 아웃바운드 허용 여부 |
| `no_gateway` (게이트웨이 없음) | 계정에 단지 게이트웨이가 연결돼 있는지 (앱에서 기기 목록이 보이는지) |
| 로그인은 되는데 기기가 0개 | 진단 데이터의 `devices_raw` 확인. `visible: "false"` 기기는 제외됩니다 |
| 엔티티가 일부만 생김 | `devices_raw`의 `rootDevice` / `subDevice[].sort`가 아직 지원하지 않는 이름일 수 있음 → 로그의 `unknown` 항목 확인 |

## 라이선스 및 출처

- Ruvie 클라우드 API 명세 참고: [jaebong-human/commax-mcp](https://github.com/jaebong-human/commax-mcp)
- 이 저장소는 코맥스와 무관한 비공식 프로젝트입니다.
