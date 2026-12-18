"""BizRadar：统一入口，默认日批。此文件不创建调度。"""
from pathlib import Path
import os,sys
root=Path(os.getenv('HERMES_HOME') or Path.home()/'.hermes')
script=root/'skills/business/biz-mine/scripts/bizradar.py'
if __name__=='__main__':
    os.execv(sys.executable,[sys.executable,str(script),*(sys.argv[1:] or ['daily'])])

