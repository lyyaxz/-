# -*- coding: utf-8 -*-
"""CampusAuthApp 开发入口；打包后同一入口也负责后台 worker。"""
import sys
from app.main import main

if __name__ == "__main__":
    sys.exit(main())
