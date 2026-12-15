# 共享评测镜像

算法带刷题单的本地运行、上机考试本地运行和本站比赛正式提交共用 app.services.coding_judge 与 [judge].image，默认 scu-judge:1。支持 C++11、C++20、C、Python 3；编译内存默认 512 MB，运行内存沿用配置。正式比赛不返回隐藏测试的输入、输出及运行日志。远端提交仍交由洛谷或 LeetCode 评测。

镜像标签按必需语言集合检查，允许新增语言和调整顺序。升级时需同步代码和镜像。使用服务账号、相同 SCU_CONFIG 和 TMPDIR 运行 python -m scripts.check_judge --run，验证四种语言与 LeetCode 函数样例。
