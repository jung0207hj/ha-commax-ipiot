# COMMAX IP Home IoT (Ruvie) — Home Assistant 커스텀 통합 v0.1.1 설치 가이드

코맥스 **IPHomeIoT(루비)** 클라우드 계정을 Home Assistant(HA)와 연동하는 커스텀 통합입니다.
비용은 **0원**이며, 클라우드 API(`biz.ruvie.co.kr:4000` 로그인 → `api.ruvie.co.kr:4100` 기기 조회·제어)를 사용합니다.

> 공식 통합이 아니며, 공개된 API 명세를 바탕으로 만든 개인용 커스텀 통합입니다.

---

## 저장소 구성

```
ha-commax-ipiot/
├── README.md                         ← 개요·HACS 설치 안내
├── INSTALL_KO.md                     ← 이 문서
├── hacs.json
├── tests/                            (단위 테스트)
└── custom_components/
    └── commax_ipiot/
        ├── __init__.py               (DataUpdateCoordinator, hass.data, unload)
        ├── api.py                    (Ruvie OAuth + REST 클라이언트, 401 자동 재로그인)
        ├── config_flow.py            (UI 로그인 화면 + 옵션)
        ├── const.py                  (상수·기기 분류·값 파싱)
        ├── entity.py                 (공통 엔티티 베이스)
        ├── climate.py                (보일러: heat/off, 현재·목표 온도)
        ├── switch.py                 (조명·일반 스위치·대기전력 + 가스밸브 잠금 전용)
        ├── fan.py                    (환기시스템: 전원·풍량·모드)
        ├── sensor.py                 (전력·검침·공기질·온도·습도 등 읽기 전용)
        ├── diagnostics.py            (비밀번호/토큰 REDACTED + 기기 원본 JSON)
        ├── manifest.json
        └── translations/
            ├── ko.json
            └── en.json
```

---

## 1단계 — 설치하기

### 방법 HACS. 사용자 지정 저장소로 설치 (권장)

1. **HACS → ⋮ → 사용자 지정 저장소(Custom repositories)**
2. 저장소 `https://github.com/jung0207hj/ha-commax-ipiot`, 유형 `Integration` 으로 추가
3. HACS → **통합(Integrations)** 에서 `COMMAX IP Home IoT` 검색 → **다운로드**
4. Home Assistant 재시작 후 아래 **3단계**로 이동

### 방법 A~C. 수동 설치

가장 중요한 것은 최종 경로가 아래처럼 되는 것입니다.

```
<HA config 폴더>/custom_components/commax_ipiot/__init__.py
```

`commax_ipiot/commax_ipiot/__init__.py` 처럼 **폴더가 두 겹**이 되면 HA가 인식을 못 합니다.

#### 방법 A. 파일 편집기(File Editor) 애드온 — 제일 간단

1. HA 왼쪽 메뉴 → **File editor** 애드온 열기 (없으면 설정 → 애드온 → 애드온 스토어에서 *File editor* 설치)
2. `config` 폴더에서 `custom_components` 폴더가 있는지 확인 (없으면 새 폴더로 만들기)
3. `custom_components` 안에 `commax_ipiot` 폴더를 만들고, 이 저장소의 파일들을 폴더 구조 그대로 올리기
   - `custom_components/commax_ipiot/*.py` (7개 + `entity.py`)
   - `custom_components/commax_ipiot/manifest.json`
   - `custom_components/commax_ipiot/translations/ko.json`, `en.json`
4. 파일 편집기에서 폴더째 업로드하는 기능이 없으면, 파일을 하나씩 **새 파일**로 만들어 내용을 붙여넣어도 됩니다.

#### 방법 B. Samba share / Windows·Mac에서 폴더 복사

1. HA에 **Samba share** 애드온이 켜져 있으면 탐색기에서 `\\homeassistant\config` (Mac은 `smb://homeassistant/config`)로 접속
2. 이 저장소의 `custom_components/commax_ipiot` 폴더를 `<config>/custom_components/` 안에 그대로 복사
3. 결과: `config/custom_components/commax_ipiot/manifest.json` 이 보이면 성공

#### 방법 C. SSH / 터미널 애드온

```bash
cd /config/custom_components
git clone https://github.com/jung0207hj/ha-commax-ipiot.git ha-commax-ipiot-tmp
cp -r ha-commax-ipiot-tmp/custom_components/commax_ipiot ./commax_ipiot
rm -rf ha-commax-ipiot-tmp
ls /config/custom_components/commax_ipiot/
```

---

## 2단계 — Home Assistant 재시작

새 커스텀 통합은 재시작해야 로드됩니다.

- **설정 → 시스템 → 다시 시작 → Home Assistant 다시 시작**
- 재시작 후 **설정 → 시스템 → 로그**에서 오류가 없는지 한번 봅니다. (정상이면 통합을 추가하기 전까지는 `commax_ipiot` 로그가 거의 없습니다.)

---

## 3단계 — 통합 추가(로그인)

1. **설정 → 기기 및 서비스 → 통합 구성요소 추가(+ 버튼)**
2. 검색창에 `COMMAX` 입력 → **COMMAX IP Home IoT (Ruvie)** 선택
3. 아래처럼 입력:
   | 항목 | 값 |
   | --- | --- |
   | 아이디 (IPHomeIoT 계정) | `<본인 아이디>` |
   | 비밀번호 | IPHomeIoT 앱 로그인 비밀번호 |
   | 상태 갱신 주기(초) | 기본 `30` (그대로 두면 됨, 10~600 가능) |
   | API 주소 (고급) | 기본 `https://api.ruvie.co.kr:4100` (그대로 두면 됨) |
4. **제출**. 로그인 → 게이트웨이 조회 → 기기 목록 조회까지 자동으로 확인한 뒤 통합이 추가됩니다.
   - 실패하면 화면에 한국어로 원인이 표시됩니다:
     - *아이디 또는 비밀번호가 올바르지 않습니다* → IPHomeIoT 앱에 로그인되는 계정인지 확인
     - *단지 게이트웨이를 찾지 못했습니다* → 계정에 게이트웨이가 연결돼 있는지 확인
     - *서버에 연결하지 못했습니다* → 인터넷/API 주소 확인
5. 추가되면 **기기 및 서비스**에 `COMMAX IPHomeIoT (<본인 아이디>)` 항목과 기기들이 생깁니다.

### 만들어지는 엔티티

| 플랫폼 | 대상 | 기능 |
| --- | --- | --- |
| `climate` | 보일러 (`boiler`/`thermostat`) | 켜기(heat)/끄기(off), 현재 온도, 목표 온도 5~40°C (1도 단위) |
| `switch` | 조명·일반 스위치·대기전력 콘센트 (`light`, `switch`, `standbyPowerSwitch`) | on/off |
| `switch` | 가스밸브 (`lock`, `gasLock`/`gasValve`) | **잠금(끄기 → `lock`)만 가능**. 켜기(해제)는 안전상 거부 |
| `fan` | 환기시스템 (`fanSystem`) | 전원, 풍량(low/medium/high), 모드(auto/bypass/manual) |
| `sensor` | 검침·환경 (`electricMeter`, `gasMeter`, `waterMeter`, `warmMeter`, `heatMeter`, `airQuality10`, `airQuality2.5`, `co2`, `airTemperature`, `humidity`) | 읽기 전용 수치 |

- 모르는 `rootDevice`/`sort`가 들어와도 **크래시 없이 건너뛰고** 로그에 구조만 남깁니다.
- `visible: "false"` 기기는 목록에서 제외됩니다.
- 보일러의 `airTemperature`는 climate 엔티티의 현재 온도로 쓰이고, 중복 센서는 만들지 않습니다.

---

## 4단계 — 첫 확인 포인트 (진단 데이터 다운로드)

### ① 진단(diagnostics) 내려받기 — 기기 구조 확인용

1. **설정 → 기기 및 서비스 → COMMAX IPHomeIoT (<본인 아이디>)** 클릭
2. 오른쪽 위 **⋮ (점 3개) → 진단 데이터 다운로드**
3. 내려받은 JSON 파일에서:
   - `coordinator.classified` — 각 기기가 어떤 플랫폼으로 분류됐는지 (`climate`/`switch`/`fan`/`lock`/`sensor`/`unknown`)
   - `devices_raw` — 코맥스 서버가 준 **원본 기기 목록**(`rootDevice`, `nickname`, `subDevice[].sort`, `value`, `type`, `option1/2`, `precision`)
   - `api.gateway_no`, `api.server_iot` — 게이트웨이 번호와 서버 정보
   - `entry.data.password` / 토큰은 **`**REDACTED**`** 로 가려져 있습니다.

기기가 안 보이거나 제어가 안 될 때는 이 JSON의 `devices_raw`만 보면 원인을 알 수 있습니다.
(기기 이름·별명이 들어 있으니 공개 게시판에는 그대로 올리지 말고 필요한 부분만 가려서 공유하세요.)

### ② 로그 확인

**설정 → 시스템 → 로그**에서 `commax_ipiot` 검색(또는 오른쪽 위 로드 → 로그 다운로드)으로 아래 메시지를 확인:

- `COMMAX IP Home IoT 기기 N개를 불러왔습니다. 분류: {...}`
- `알 수 없는 기기 구조라 건너뜁니다: rootDevice=... subDevice sorts=[...]`
- `알 수 없는 subDevice 항목이 있습니다: ... unknown=[...]`

### ③ 실제 동작 확인

- 보일러 온도/모드를 바꿔 보고 2초 뒤 자동 새로고침으로 상태가 맞는지 확인
- 조명 하나 켜고 끄기
- 가스밸브는 **끄기(잠금)** 만 테스트 (켜기는 일부러 막아 둠)
- HA를 재시작한 뒤에도 엔티티 상태가 정상인지 확인

### ④ 옵션 변경 (선택)

통합 항목 → **구성** 버튼(또는 ⋮ → 옵션)에서 **상태 갱신 주기**와 **API 주소**를 바꿀 수 있습니다.
주기를 바꾸면 저장 즉시 통합이 다시 로드됩니다. 아이디/비밀번호를 바꾸려면 통합을 삭제 후 다시 추가하세요.

---

## 문제 해결

| 증상 | 확인할 것 |
| --- | --- |
| 통합 검색해도 안 나옴 | 폴더가 두 겹(`commax_ipiot/commax_ipiot`)은 아닌지, HA 재시작을 했는지, `manifest.json`이 `commax_ipiot` 폴더 바로 안에 있는지 |
| `invalid_auth` | IPHomeIoT 앱(3.x)에 로그인되는 계정인지. 코맥스 스마트홈 앱 계정과는 다릅니다 |
| `cannot_connect` | HA의 인터넷 연결, 라우터/방화벽에서 4000·4100 포트 아웃바운드 허용 여부 |
| `no_gateway` | 이 계정에 단지 게이트웨이가 연결돼 있는지 (앱에서 기기 목록이 보이는지) |
| 로그인은 되는데 기기가 0개 | diagnostics의 `devices_raw` 확인. `visible: "false"` 로 내려오는 기기는 제외됩니다 |
| 엔티티가 일부만 생김 | `devices_raw`의 `rootDevice`/`subDevice[].sort`가 위 표에 없는 이름일 수 있음 → 로그의 `unknown` 항목 확인 |
| 보일러 온도가 0.5도 단위로 안 바뀜 | 월패드가 정수(1°C)만 받습니다. 5~40°C 범위로 반올림해 전송합니다 |
| 며칠 지나면 상태가 안 바뀜 | 토큰 만료 시 HTTP 401을 받으면 자동 재로그인 후 1회 재시도합니다. 계속되면 로그 확인 |

## 삭제 방법

1. **설정 → 기기 및 서비스 → COMMAX IPHomeIoT** → 통합 삭제(⋮ → 삭제)
2. HA 재시작 후 `config/custom_components/commax_ipiot` 폴더 삭제
3. 다시 재시작

## 참고 / 주의

- 이 통합은 코맥스 공식 제품이 아니며, 공개 자료(`jaebong-human/commax-mcp`의 Ruvie 클라우드 API 명세)를 바탕으로 만든 개인용 커스텀 통합입니다.
- API 주소·클라이언트 ID 등은 IPHomeIoT 앱이 쓰는 값을 그대로 사용합니다.
- 비밀번호는 HA의 설정 저장소(`config/.storage`)에만 저장되며, 로그·오류 메시지·진단 파일에는 남지 않습니다.
- 클라우드 API는 서비스 사정으로 예고 없이 바뀔 수 있습니다. 갑자기 인증이 실패하면 앱 버전/API 변경 여부를 먼저 확인해 보세요.
- 이 통합은 HA가 인터넷으로 코맥스 서버에 주기적으로 접속(`cloud_polling`)합니다. 기본 30초이며, 트래픽을 아끼려면 60초 이상으로 올려도 됩니다.
