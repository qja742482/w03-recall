"""원본 데이터가 없는 환경(저장소를 새로 받은 경우)에서 원본이 필요한 테스트만 건너뛴다.

원본 CSV(data/original/)는 수업 자료라 저장소에 없다. 그 파일이 없어서 생긴
FileNotFoundError 로 실패한 테스트는 '실패'가 아니라 '건너뜀'으로 처리한다.
다른 이유의 실패는 그대로 실패로 남는다.
샘플 데이터로 돌아가는 테스트는 tests/test_sample_data.py 에 따로 있다.
"""
import pytest

_MARK = "원본 CSV"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if call.excinfo is None or not call.excinfo.errisinstance(FileNotFoundError):
        return
    if _MARK not in str(call.excinfo.value):
        return
    report.outcome = "skipped"
    report.longrepr = (str(item.fspath), (item.location[1] or 0),
                       "Skipped: 원본 데이터(data/original)가 없어 건너뜀")