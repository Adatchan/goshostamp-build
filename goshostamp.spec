# -*- mode: python -*-
# ビルド: pyinstaller goshostamp.spec
a = Analysis(
    ['main.py'],
    datas=[('goshostamp/resources/shouko_template.xlsx', 'goshostamp/resources')],
    hiddenimports=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    name='GoshoStamp',
    console=False,           # コンソール非表示
    icon=None,
    upx=False,
)
