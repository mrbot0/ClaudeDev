def test_avt_importable():
    import avt
    assert avt.__version__ == "0.1.0"


def test_project_root_fixture(project_root):
    import os
    assert os.environ["AVT_PROJECT_ROOT"] == str(project_root)
