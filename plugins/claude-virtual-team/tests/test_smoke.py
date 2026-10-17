def test_cvt_importable():
    import cvt
    assert cvt.__version__ == "0.1.0"


def test_project_root_fixture(project_root):
    import os
    assert os.environ["CVT_PROJECT_ROOT"] == str(project_root)
