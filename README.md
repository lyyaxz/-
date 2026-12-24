# 长明——校园网自动认证与保活程序

> 适用于川电机校园网环境的自动校园网认证与保活程序（Windows 桌面应用）


版本：2.0.0  
适用项目：校园网掉线自动重连系统 V2.0  
编制人：龚志豪

## 1. 这是什么

在原有 V2.0 脚本外增加的 Windows 桌面应用，不重写认证算法，也不改路由器侧脚本。应用仍执行原有的三重守门、标志验签、认证互斥、独立桌面、页面标定与事件触发流程。

主要功能：

- 毛玻璃界面：浅色渐变光晕背景、半透明侧边栏与卡片、高光边框、柔和阴影和线性导航图标。
- 运行状态：外网、校园网环境、看门狗心跳、认证模式与最近检测时间。
- 常用操作：立即检测、立即认证、暂停应用认证、启动或停止应用看门狗。
- 实时日志：按来源查看、关键字筛选、导出文本。
- 参数设置：探测周期、BRAS 等待、事件触发、认证桌面、profile 与模板阈值。
- 凭据管理：写入或删除 Windows 凭据管理器中的门户凭据，不回显已保存密码。
- 部署与接管：安装新计划任务、禁用旧任务、恢复旧任务；旧版不会被删除。
- 系统托盘：关闭主窗口后保留托盘入口；后台 worker 与界面相互独立。

## 2. 直接运行

双击 `CampusAuthApp.exe`。单文件已包含 Python、PySide6、OpenCV、ddddocr、onnxruntime 及 V2.0 脚本，不要求目标电脑安装 Python。

首次启动需要解压运行组件，可能等待数秒。程序为个人构建、未购买代码签名证书，如 SmartScreen 提示，请核对文件来源后选择“仍要运行”。

运行数据位于：

```text
%LOCALAPPDATA%\CampusAuthApp\campus_watchdog
```

其中保存 config.json、日志、profile、DPAPI 密钥文件和独立 Edge 配置。移动 exe 不会自动迁移这些数据。

## 3. 从旧版脚本切换到应用

**不要让两套 watchdog 长期并行。** 切换前旧任务保持原样，可先打开应用检查界面和网络状态。

推荐顺序：

1. 打开“运行状态”，点击“立即检测”，确认外网与 MT5000 状态正常。
2. 打开“部署与接管”，点击“安装应用计划任务”。
3. 确认新任务名称和路径无误后，点击“安装并接管旧版”。
4. 接管会启动 `CampusAuthApp-Watchdog`、`CampusAuthApp-Guard`，并停止、禁用 `CampusAuthWatchdog`、`CampusAuthGuard`。
5. 返回运行状态，确认看门狗心跳正常，再观察至少一个完整掉线恢复周期。

接管不会删除旧源码、旧日志或旧计划任务。需要回退时，点击“恢复旧版脚本任务”：应用任务会停止并卸载，旧任务重新启用。

“暂停应用认证”只暂停新应用的 guard，不会暂停旧版计划任务。手动“立即认证”不受暂停开关影响。

## 4. 凭据与浏览器

应用读取 `campus-network/portal` 通用凭据。若之前已运行 V2.0，通常无需重新输入；否则在“凭据管理”页保存账号密码。

注意两套密码存储并不相同：

- Windows 凭据管理器：供脚本在输入框未预填时补输。
- Edge 浏览器配置：供页面自动填充，由 Edge 自己维护。

新应用使用独立的 `%LOCALAPPDATA%\CampusAuthApp\campus_watchdog\_edge_auth_profile`，不复制旧浏览器 Cookie 或保存密码。首次认证请观察日志；如浏览器预填未生效，脚本应使用凭据管理器补输。更换校园网密码后，两处都要更新。

## 5. 使用边界

- 仅当 MT5000 可达、WAN 属于校园网段且 Portal 条件满足时才自动认证；热点或普通宽带下不会提交凭据。
- 锁屏时不执行 SendInput 认证，解锁后由事件补偿探测。
- 独立桌面失败时可按配置降级为前台认证；前台模式会短暂打扰约 13 秒。
- 45 秒 BRAS 等待来自实测，不建议仅为追求速度而缩短。
- 当前脚本沿用本机 MT5000 SSH 私钥路径 `C:\Users\Xz\.ssh\mt5000_ed25519`，并假定 Edge 位于系统默认安装目录。迁移到其他 Windows 用户或其他电脑时，需要同步调整这些环境依赖。
- exe 未做真实校园网环境之外的通用性承诺；Portal 改版后需要重新标定 profile。

## 6. 开发与重新打包

推荐使用 64 位 Python 3.12：

```powershell
python -m pip install -r requirements-app.txt
python main.py
python build_app.py
```

输出：`dist\CampusAuthApp.exe`。

开发模式启动后台 worker：

```powershell
python main.py --worker watchdog
python main.py --worker guard -- --pending-only
python main.py --worker guard -- --check-only
python main.py --worker guard -- --manual-login
```

打包后把 `python main.py` 换成 `CampusAuthApp.exe` 即可。`--check-only` 返回 4 表示应用看门狗未运行；它不会拉起新进程。

自检命令：

```powershell
python self_test.py                 # 源码离线自检，不改计划任务
python self_test.py --network       # 追加真实网络探测
CampusAuthApp.exe --worker selftest # 在打包进程内验证 DPAPI 与 OCR 模型
```

## 7. 排障

- 看门狗未运行：先在运行状态点击“启动守护”；需要登录自启时安装应用计划任务。
- 凭据缺失：在凭据管理页重新保存，然后手动认证一次。
- 独立桌面失败：查看 `desktop_auth.log` 与 `campus_native.log`，必要时将认证桌面改为前台模式对照测试。
- 页面定位失败：查看 `_debug` 目录中的调试图，重新运行 `calibrate_profile.py` 标定。
- 非校园网环境：这是预期的安全拦截，不应绕过。
- 需要完整回滚：使用“恢复旧版脚本任务”，不要直接删除旧目录。
