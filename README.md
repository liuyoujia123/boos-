# BOSS 直聘自动投递 Agent

基于 Playwright + DeepSeek LLM 的 BOSS 直聘自动投递工具，支持自动搜索岗位、LLM 智能匹配、一键投递。

## 功能

- **自动搜索**：根据配置的关键词和城市，在 BOSS 直聘上自动搜索岗位
- **智能匹配**：调用 DeepSeek 大模型分析简历与岗位的匹配度，过滤不合适的岗位
- **自动投递**：对匹配度达标的岗位自动点击"立即沟通"并发送招呼语
- **反检测**：拟人化鼠标轨迹、随机延时、频率限制，降低风控风险
- **HR 消息监控**：后台监控 HR 回复，支持自动回复

## 项目结构

```
├── main.py                 # 主入口
├── config/
│   ├── user_profile.yaml   # 用户配置（求职意向、薪资、城市等）
│   └── settings.py         # 配置加载模块
├── automation/
│   ├── browser.py          # 浏览器管理
│   ├── login.py            # 登录模块
│   ├── job_scraper.py      # 岗位搜索与抓取
│   ├── job_detail.py       # 岗位详情解析
│   ├── applier.py          # 投递执行
│   └── profile_fetcher.py  # 从 BOSS 直聘读取求职配置
├── llm/
│   ├── deepseek_client.py  # DeepSeek API 客户端
│   └── matcher.py          # 岗位匹配度分析
├── resume/
│   ├── pdf_parser.py       # 简历 PDF 解析
│   └── resume_sender.py    # 简历/招呼语发送
├── utils/
│   ├── logger.py           # 日志
│   └── anti_detect.py      # 反检测工具
├── storage/
│   ├── db.py               # SQLite 数据库
│   └── models.py           # 数据模型
└── resume.pdf              # 你的简历 PDF
```

## 环境要求

- Python 3.10+
- Chrome 浏览器

## 安装

```bash
pip install -r requirements.txt
playwright install chromium
```

## 配置

### 1. 设置环境变量

创建 `.env` 文件：

```env
DEEPSEEK_API_KEY=你的DeepSeek_API_Key
BOSS_PHONE=你的BOSS直聘手机号（可选，用于手动输入）
```

### 2. 修改求职意向

编辑 `config/user_profile.yaml`：

```yaml
job_prefs:
  keywords:        # 搜索关键词
    - "Agent开发"
    - "AI应用开发"
  cities:          # 目标城市
    - "北京"
    - "上海"
  min_salary: 7000 # 最低月薪
  max_salary: 0    # 最高月薪（0 表示无上限）
  job_type: "全职" # 全职/实习/兼职
```

### 3. 放入简历

将你的 PDF 简历放到项目根目录，命名为 `resume.pdf`。

## 运行

```bash
python main.py
```

首次运行会打开浏览器窗口，需要手动扫码登录 BOSS 直聘。登录成功后 cookies 会被保存，后续运行可自动登录。

## 工作流程

1. 解析 PDF 简历，提取技能、经验等信息
2. 打开浏览器，登录 BOSS 直聘
3. 读取你在 BOSS 直聘上的求职配置（与本地配置合并）
4. 按关键词 + 城市逐组搜索岗位
5. 对每个岗位打开详情页，提取 JD
6. 调用 DeepSeek 分析匹配度（硬性约束 + 技能/经验/学历匹配）
7. 匹配达标则自动点击"立即沟通"投递
8. 后台监控 HR 消息

## 匹配规则

LLM 匹配时的硬性约束（一票否决）：
- 岗位类型必须为全职
- 月薪不低于配置的最低值
- 过滤暑期实习、转正实习等岗位
- 过滤 Java、C++ 岗位（与本求职方向不匹配）

## 注意事项

- 投递频率受 `anti_detect` 配置限制，默认每小时最多 50 次、每天最多 60 次
- 建议在工作时间（9:00-18:00）运行
- 首次使用建议先用少量关键词、单城市测试
