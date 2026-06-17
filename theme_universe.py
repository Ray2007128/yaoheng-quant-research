"""
曜衡投研台：行业 / 主题 / 产业链分层地图

用途：
1. 定义“大行业 → 细分行业 / 产业链环节 → 美股标的”的基础结构。
2. 为后续行业热力图、资讯事件评分、主题强度评分、每日决策单提供统一底层分类。
3. 支持根据股票代码反查所属主题。
4. 支持根据资讯文本关键词粗分类到大行业和细分行业。
5. 仅用于研究模拟，不构成任何真实交易建议。

设计原则：
- 不把“AI、黄金、铜、创新药”简单做成平级标签。
- 采用多层结构：
  第一层：大行业 / 大主题
  第二层：细分行业 / 产业链环节
  第三层：美股标的 / ETF / 关键词
- UI 未来可以基于本文件生成蓝白色方格纸热力图：
  大行业热力图 → 点击进入细分行业热力图 → 点击查看股票与事件评分。
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional


MODULE_VERSION = "1.0.0"
RESEARCH_MODE = "simulation_only"


# ============================================================
# 主题宇宙
# ============================================================

THEME_UNIVERSE: Dict[str, Dict[str, Any]] = {
    "ai_technology": {
        "name": "AI / 科技基础设施",
        "display_name": "AI / 科技",
        "description": "人工智能算力、数据中心、端侧 AI、AI 应用、机器人和自动驾驶相关产业链。",
        "keywords_cn": [
            "人工智能",
            "AI",
            "大模型",
            "算力",
            "数据中心",
            "端侧AI",
            "机器人",
            "自动驾驶",
            "云厂商",
            "Capex",
        ],
        "keywords_en": [
            "artificial intelligence",
            "AI",
            "LLM",
            "compute",
            "datacenter",
            "data center",
            "GPU",
            "robotics",
            "autonomous driving",
            "capex",
        ],
        "subthemes": {
            "ai_compute": {
                "name": "AI 算力 / GPU",
                "description": "GPU、AI 加速器、AI 服务器、算力基础设施。",
                "symbols": [
                    "NVDA",
                    "AMD",
                    "AVGO",
                    "MRVL",
                    "SMCI",
                    "DELL",
                    "HPE",
                    "ARM",
                ],
                "etfs": [
                    "SMH",
                    "SOXX",
                    "AIQ",
                    "BOTZ",
                ],
                "keywords_cn": [
                    "GPU",
                    "AI芯片",
                    "算力",
                    "AI服务器",
                    "推理芯片",
                    "训练芯片",
                    "英伟达",
                    "数据中心芯片",
                ],
                "keywords_en": [
                    "GPU",
                    "AI accelerator",
                    "AI server",
                    "inference chip",
                    "training chip",
                    "Nvidia",
                ],
            },
            "datacenter_power_cooling": {
                "name": "数据中心 / 电力 / 液冷",
                "description": "数据中心建设、供电、散热、液冷、机房基础设施。",
                "symbols": [
                    "VRT",
                    "ETN",
                    "PWR",
                    "CEG",
                    "NEE",
                    "GEV",
                    "ANET",
                    "DLR",
                    "EQIX",
                ],
                "etfs": [
                    "XLU",
                    "VPN",
                    "SRVR",
                ],
                "keywords_cn": [
                    "数据中心",
                    "液冷",
                    "电力",
                    "变压器",
                    "电网",
                    "机房",
                    "服务器散热",
                    "算力供电",
                ],
                "keywords_en": [
                    "datacenter",
                    "data center",
                    "liquid cooling",
                    "power grid",
                    "electricity demand",
                    "cooling",
                    "server rack",
                ],
            },
            "optical_networking": {
                "name": "光模块 / 网络设备",
                "description": "AI 数据中心网络、交换机、光通信、互联设备。",
                "symbols": [
                    "ANET",
                    "CIEN",
                    "COHR",
                    "LITE",
                    "CSCO",
                    "AVGO",
                    "MRVL",
                ],
                "etfs": [
                    "IGN",
                    "IYZ",
                ],
                "keywords_cn": [
                    "光模块",
                    "交换机",
                    "光通信",
                    "以太网",
                    "网络设备",
                    "光互联",
                ],
                "keywords_en": [
                    "optical module",
                    "switch",
                    "ethernet",
                    "networking",
                    "optical communication",
                    "interconnect",
                ],
            },
            "edge_ai_devices": {
                "name": "端侧 AI / AI 终端",
                "description": "AI 手机、AI PC、AR 眼镜、消费电子端侧智能。",
                "symbols": [
                    "AAPL",
                    "QCOM",
                    "MSFT",
                    "GOOGL",
                    "META",
                    "SNAP",
                    "HPQ",
                    "DELL",
                ],
                "etfs": [
                    "XLK",
                    "QQQ",
                    "XLC",
                ],
                "keywords_cn": [
                    "AI手机",
                    "AI PC",
                    "端侧AI",
                    "AR眼镜",
                    "智能终端",
                    "消费电子",
                ],
                "keywords_en": [
                    "AI phone",
                    "AI PC",
                    "edge AI",
                    "AR glasses",
                    "smart device",
                    "consumer electronics",
                ],
            },
            "ai_applications": {
                "name": "AI 应用 / 软件",
                "description": "AI 办公、AI 搜索、AI 互联网应用、企业软件。",
                "symbols": [
                    "MSFT",
                    "GOOGL",
                    "META",
                    "AMZN",
                    "CRM",
                    "NOW",
                    "ADBE",
                    "PLTR",
                    "SNOW",
                    "DDOG",
                ],
                "etfs": [
                    "IGV",
                    "SKYY",
                    "CLOU",
                    "QQQ",
                ],
                "keywords_cn": [
                    "AI应用",
                    "办公软件",
                    "企业软件",
                    "AI搜索",
                    "Agent",
                    "云软件",
                ],
                "keywords_en": [
                    "AI application",
                    "software",
                    "agent",
                    "enterprise software",
                    "AI search",
                    "cloud software",
                ],
            },
            "robotics_autonomy": {
                "name": "机器人 / 自动驾驶",
                "description": "工业机器人、人形机器人、自动驾驶、机器视觉和执行器。",
                "symbols": [
                    "TSLA",
                    "ISRG",
                    "ROK",
                    "TER",
                    "SYM",
                    "MBLY",
                    "AUR",
                    "NVDA",
                    "ABBNY",
                ],
                "etfs": [
                    "BOTZ",
                    "ROBO",
                    "ARKQ",
                ],
                "keywords_cn": [
                    "机器人",
                    "人形机器人",
                    "自动驾驶",
                    "机器视觉",
                    "执行器",
                    "传感器",
                ],
                "keywords_en": [
                    "robotics",
                    "humanoid robot",
                    "autonomous driving",
                    "machine vision",
                    "actuator",
                    "sensor",
                ],
            },
        },
    },

    "semiconductors_electronics": {
        "name": "半导体 / 电子",
        "display_name": "半导体 / 电子",
        "description": "芯片设计、晶圆制造、半导体设备、材料、存储、EDA 与电子制造。",
        "keywords_cn": [
            "半导体",
            "芯片",
            "晶圆",
            "存储",
            "先进封装",
            "设备",
            "材料",
        ],
        "keywords_en": [
            "semiconductor",
            "chip",
            "wafer",
            "memory",
            "advanced packaging",
            "equipment",
            "materials",
        ],
        "subthemes": {
            "chip_design": {
                "name": "芯片设计",
                "description": "GPU、CPU、通信芯片、模拟芯片、定制芯片设计。",
                "symbols": [
                    "NVDA",
                    "AMD",
                    "AVGO",
                    "QCOM",
                    "MRVL",
                    "TXN",
                    "ADI",
                    "MCHP",
                    "NXPI",
                ],
                "etfs": [
                    "SMH",
                    "SOXX",
                ],
                "keywords_cn": [
                    "芯片设计",
                    "Fabless",
                    "通信芯片",
                    "模拟芯片",
                    "ASIC",
                ],
                "keywords_en": [
                    "chip design",
                    "fabless",
                    "ASIC",
                    "analog chip",
                    "communication chip",
                ],
            },
            "foundry_manufacturing": {
                "name": "晶圆制造 / 代工",
                "description": "晶圆代工、先进制程、成熟制程和制造产能。",
                "symbols": [
                    "TSM",
                    "INTC",
                    "UMC",
                    "GFS",
                    "ASX",
                ],
                "etfs": [
                    "SMH",
                    "SOXX",
                ],
                "keywords_cn": [
                    "晶圆代工",
                    "先进制程",
                    "成熟制程",
                    "产能利用率",
                    "晶圆厂",
                ],
                "keywords_en": [
                    "foundry",
                    "wafer manufacturing",
                    "advanced node",
                    "capacity utilization",
                    "fab",
                ],
            },
            "semicap_equipment": {
                "name": "半导体设备",
                "description": "光刻、刻蚀、沉积、检测、清洗等半导体设备。",
                "symbols": [
                    "ASML",
                    "AMAT",
                    "LRCX",
                    "KLAC",
                    "TER",
                    "ACLS",
                    "ONTO",
                ],
                "etfs": [
                    "SMH",
                    "SOXX",
                ],
                "keywords_cn": [
                    "半导体设备",
                    "光刻",
                    "刻蚀",
                    "沉积",
                    "检测",
                    "清洗",
                ],
                "keywords_en": [
                    "semiconductor equipment",
                    "lithography",
                    "etch",
                    "deposition",
                    "metrology",
                    "inspection",
                ],
            },
            "memory_storage": {
                "name": "存储芯片",
                "description": "DRAM、NAND、HBM、SSD、存储周期。",
                "symbols": [
                    "MU",
                    "WDC",
                    "STX",
                    "SIMO",
                ],
                "etfs": [
                    "SMH",
                    "SOXX",
                ],
                "keywords_cn": [
                    "存储",
                    "DRAM",
                    "NAND",
                    "HBM",
                    "SSD",
                    "存储涨价",
                ],
                "keywords_en": [
                    "memory",
                    "DRAM",
                    "NAND",
                    "HBM",
                    "SSD",
                    "storage pricing",
                ],
            },
            "materials_packaging": {
                "name": "半导体材料 / 先进封装",
                "description": "电子化学品、硅片、封装、测试、先进封装。",
                "symbols": [
                    "ENTG",
                    "COHR",
                    "AMKR",
                    "TSM",
                    "ASX",
                    "CCMP",
                ],
                "etfs": [
                    "SMH",
                    "SOXX",
                ],
                "keywords_cn": [
                    "半导体材料",
                    "电子化学品",
                    "硅片",
                    "先进封装",
                    "封测",
                ],
                "keywords_en": [
                    "semiconductor materials",
                    "electronic chemicals",
                    "wafer",
                    "advanced packaging",
                    "OSAT",
                ],
            },
        },
    },

    "resources_metals": {
        "name": "资源 / 有色 / 贵金属",
        "display_name": "资源 / 有色",
        "description": "铜、黄金、白银、铝、锂、稀土、铁矿石、钢铁、铀和综合矿业。",
        "keywords_cn": [
            "有色金属",
            "资源",
            "铜",
            "黄金",
            "白银",
            "铝",
            "锂",
            "稀土",
            "铁矿石",
            "钢铁",
            "铀",
        ],
        "keywords_en": [
            "metals",
            "mining",
            "copper",
            "gold",
            "silver",
            "aluminum",
            "lithium",
            "rare earth",
            "iron ore",
            "steel",
            "uranium",
        ],
        "subthemes": {
            "copper": {
                "name": "铜",
                "description": "铜矿、铜价、电网、AI 电力需求、供应扰动相关。",
                "symbols": [
                    "FCX",
                    "SCCO",
                    "TECK",
                    "BHP",
                    "RIO",
                    "HBM",
                    "COPX",
                ],
                "etfs": [
                    "COPX",
                    "CPER",
                    "PICK",
                ],
                "keywords_cn": [
                    "铜",
                    "铜矿",
                    "铜价",
                    "电解铜",
                    "铜供应",
                    "铜库存",
                ],
                "keywords_en": [
                    "copper",
                    "copper mine",
                    "copper price",
                    "copper supply",
                    "copper inventory",
                ],
            },
            "gold": {
                "name": "黄金",
                "description": "黄金、金矿、避险、实际利率、美元、央行购金。",
                "symbols": [
                    "NEM",
                    "GOLD",
                    "AEM",
                    "AU",
                    "GFI",
                    "KGC",
                    "GLD",
                    "GDX",
                ],
                "etfs": [
                    "GLD",
                    "IAU",
                    "GDX",
                    "GDXJ",
                ],
                "keywords_cn": [
                    "黄金",
                    "金价",
                    "金矿",
                    "避险",
                    "央行购金",
                    "实际利率",
                ],
                "keywords_en": [
                    "gold",
                    "gold price",
                    "gold miner",
                    "safe haven",
                    "central bank buying",
                    "real yield",
                ],
            },
            "silver": {
                "name": "白银",
                "description": "白银、银矿、工业金属属性和贵金属属性。",
                "symbols": [
                    "PAAS",
                    "AG",
                    "HL",
                    "SLV",
                    "SIL",
                ],
                "etfs": [
                    "SLV",
                    "SIL",
                ],
                "keywords_cn": [
                    "白银",
                    "银价",
                    "银矿",
                    "工业白银",
                ],
                "keywords_en": [
                    "silver",
                    "silver price",
                    "silver miner",
                    "industrial silver",
                ],
            },
            "aluminum": {
                "name": "铝",
                "description": "铝价、氧化铝、电解铝、能源成本和供给约束。",
                "symbols": [
                    "AA",
                    "CENX",
                    "RIO",
                    "BHP",
                ],
                "etfs": [
                    "PICK",
                    "DBB",
                ],
                "keywords_cn": [
                    "铝",
                    "铝价",
                    "氧化铝",
                    "电解铝",
                ],
                "keywords_en": [
                    "aluminum",
                    "aluminium",
                    "alumina",
                    "aluminum price",
                ],
            },
            "lithium_battery_metals": {
                "name": "锂 / 电池金属",
                "description": "锂矿、锂盐、电池材料、新能源车需求。",
                "symbols": [
                    "ALB",
                    "SQM",
                    "LAC",
                    "PLL",
                    "LIT",
                ],
                "etfs": [
                    "LIT",
                    "BATT",
                ],
                "keywords_cn": [
                    "锂",
                    "锂矿",
                    "锂价",
                    "碳酸锂",
                    "电池金属",
                ],
                "keywords_en": [
                    "lithium",
                    "lithium mine",
                    "lithium price",
                    "battery metals",
                    "carbonate",
                ],
            },
            "rare_earth": {
                "name": "稀土",
                "description": "稀土、永磁材料、供应链安全、国防和新能源相关。",
                "symbols": [
                    "MP",
                    "REMX",
                ],
                "etfs": [
                    "REMX",
                ],
                "keywords_cn": [
                    "稀土",
                    "永磁",
                    "稀土供应",
                    "关键矿产",
                ],
                "keywords_en": [
                    "rare earth",
                    "magnet",
                    "critical minerals",
                    "rare earth supply",
                ],
            },
            "iron_ore_steel": {
                "name": "铁矿石 / 钢铁",
                "description": "铁矿石、钢铁、建筑需求、制造业需求。",
                "symbols": [
                    "RIO",
                    "BHP",
                    "VALE",
                    "NUE",
                    "STLD",
                    "X",
                    "CLF",
                ],
                "etfs": [
                    "SLX",
                    "PICK",
                ],
                "keywords_cn": [
                    "铁矿石",
                    "钢铁",
                    "钢价",
                    "粗钢",
                    "钢厂",
                ],
                "keywords_en": [
                    "iron ore",
                    "steel",
                    "steel price",
                    "steelmaker",
                    "crude steel",
                ],
            },
            "uranium_nuclear": {
                "name": "铀 / 核能",
                "description": "铀矿、核电、核燃料、电力结构和长期供需。",
                "symbols": [
                    "CCJ",
                    "UUUU",
                    "NXE",
                    "UEC",
                    "URA",
                ],
                "etfs": [
                    "URA",
                    "URNM",
                ],
                "keywords_cn": [
                    "铀",
                    "核能",
                    "核电",
                    "铀矿",
                    "核燃料",
                ],
                "keywords_en": [
                    "uranium",
                    "nuclear",
                    "nuclear power",
                    "uranium miner",
                    "nuclear fuel",
                ],
            },
        },
    },

    "energy_chemicals": {
        "name": "能源 / 化工",
        "display_name": "能源 / 化工",
        "description": "石油、天然气、油服、LNG、化工、煤炭和能源价格链条。",
        "keywords_cn": [
            "石油",
            "原油",
            "天然气",
            "油价",
            "LNG",
            "油服",
            "化工",
            "煤炭",
        ],
        "keywords_en": [
            "oil",
            "crude",
            "natural gas",
            "LNG",
            "oilfield service",
            "chemical",
            "coal",
        ],
        "subthemes": {
            "integrated_oil": {
                "name": "综合油气",
                "description": "大型综合能源公司，受油价、气价、资本开支影响。",
                "symbols": [
                    "XOM",
                    "CVX",
                    "SHEL",
                    "BP",
                    "TTE",
                    "COP",
                ],
                "etfs": [
                    "XLE",
                    "VDE",
                ],
                "keywords_cn": [
                    "石油巨头",
                    "油气",
                    "原油",
                    "油价",
                    "上游油气",
                ],
                "keywords_en": [
                    "integrated oil",
                    "oil major",
                    "crude oil",
                    "oil price",
                    "upstream",
                ],
            },
            "oilfield_services": {
                "name": "油服",
                "description": "钻井、压裂、油田服务、能源资本开支。",
                "symbols": [
                    "SLB",
                    "HAL",
                    "BKR",
                    "NOV",
                ],
                "etfs": [
                    "OIH",
                    "XES",
                ],
                "keywords_cn": [
                    "油服",
                    "钻井",
                    "压裂",
                    "油田服务",
                    "能源资本开支",
                ],
                "keywords_en": [
                    "oilfield service",
                    "drilling",
                    "fracking",
                    "energy capex",
                ],
            },
            "lng_natural_gas": {
                "name": "天然气 / LNG",
                "description": "天然气价格、LNG 出口、欧洲能源、发电需求。",
                "symbols": [
                    "LNG",
                    "CHK",
                    "EQT",
                    "WMB",
                    "KMI",
                    "TRGP",
                ],
                "etfs": [
                    "UNG",
                    "FCG",
                ],
                "keywords_cn": [
                    "天然气",
                    "LNG",
                    "液化天然气",
                    "气价",
                ],
                "keywords_en": [
                    "natural gas",
                    "LNG",
                    "gas price",
                    "liquefied natural gas",
                ],
            },
            "chemicals": {
                "name": "化工",
                "description": "基础化工、特种化学品、材料和周期需求。",
                "symbols": [
                    "DOW",
                    "DD",
                    "LYB",
                    "CE",
                    "APD",
                    "LIN",
                    "SHW",
                ],
                "etfs": [
                    "XLB",
                    "VAW",
                ],
                "keywords_cn": [
                    "化工",
                    "特种化学品",
                    "基础化工",
                    "材料",
                ],
                "keywords_en": [
                    "chemical",
                    "specialty chemicals",
                    "basic chemicals",
                    "materials",
                ],
            },
        },
    },

    "healthcare_biotech": {
        "name": "医药 / 创新药 / 生命科学",
        "display_name": "医药 / 创新药",
        "description": "创新药、GLP-1、肿瘤、BD、临床、CXO/CDMO、医疗器械和生命科学工具。",
        "keywords_cn": [
            "创新药",
            "医药",
            "生物科技",
            "临床",
            "BD",
            "药品获批",
            "GLP-1",
            "CXO",
            "CDMO",
            "医疗器械",
        ],
        "keywords_en": [
            "biotech",
            "pharma",
            "clinical trial",
            "FDA approval",
            "BD",
            "GLP-1",
            "CRO",
            "CDMO",
            "medical device",
        ],
        "subthemes": {
            "large_pharma": {
                "name": "大型制药",
                "description": "现金流稳定、管线丰富、并购和产品周期驱动的大型药企。",
                "symbols": [
                    "LLY",
                    "NVO",
                    "MRK",
                    "PFE",
                    "BMY",
                    "AMGN",
                    "GILD",
                    "JNJ",
                    "ABBV",
                ],
                "etfs": [
                    "XLV",
                    "IHE",
                ],
                "keywords_cn": [
                    "大型药企",
                    "药品销售",
                    "管线",
                    "药品获批",
                    "制药",
                ],
                "keywords_en": [
                    "large pharma",
                    "drug sales",
                    "pipeline",
                    "FDA approval",
                    "pharmaceutical",
                ],
            },
            "glp1_obesity": {
                "name": "GLP-1 / 减重药",
                "description": "GLP-1、肥胖症、糖尿病和代谢疾病治疗。",
                "symbols": [
                    "LLY",
                    "NVO",
                    "VKTX",
                    "ALT",
                    "AMGN",
                ],
                "etfs": [
                    "XLV",
                    "IBB",
                ],
                "keywords_cn": [
                    "GLP-1",
                    "减重药",
                    "肥胖症",
                    "糖尿病",
                    "代谢疾病",
                ],
                "keywords_en": [
                    "GLP-1",
                    "obesity drug",
                    "weight loss drug",
                    "diabetes",
                    "metabolic disease",
                ],
            },
            "oncology_biotech": {
                "name": "肿瘤 / 创新生物药",
                "description": "肿瘤药物、抗体、ADC、细胞疗法和临床数据。",
                "symbols": [
                    "REGN",
                    "VRTX",
                    "MRNA",
                    "BNTX",
                    "EXEL",
                    "HALO",
                    "IONS",
                    "CRSP",
                ],
                "etfs": [
                    "IBB",
                    "XBI",
                ],
                "keywords_cn": [
                    "肿瘤",
                    "ADC",
                    "抗体",
                    "细胞疗法",
                    "临床数据",
                    "生物药",
                ],
                "keywords_en": [
                    "oncology",
                    "ADC",
                    "antibody",
                    "cell therapy",
                    "clinical data",
                    "biologic",
                ],
            },
            "cxo_cdmo_tools": {
                "name": "CXO / CDMO / 生命科学工具",
                "description": "研发外包、生产外包、实验室工具、生命科学耗材。",
                "symbols": [
                    "TMO",
                    "DHR",
                    "A",
                    "IQV",
                    "CRL",
                    "WST",
                ],
                "etfs": [
                    "IHI",
                    "XLV",
                ],
                "keywords_cn": [
                    "CXO",
                    "CDMO",
                    "CRO",
                    "生命科学工具",
                    "实验室设备",
                ],
                "keywords_en": [
                    "CRO",
                    "CDMO",
                    "life science tools",
                    "lab equipment",
                    "outsourcing",
                ],
            },
            "medical_devices": {
                "name": "医疗器械",
                "description": "手术机器人、医疗设备、耗材、诊断和长期创新器械。",
                "symbols": [
                    "ISRG",
                    "SYK",
                    "MDT",
                    "ABT",
                    "BSX",
                    "EW",
                    "DXCM",
                ],
                "etfs": [
                    "IHI",
                    "XLV",
                ],
                "keywords_cn": [
                    "医疗器械",
                    "手术机器人",
                    "诊断",
                    "耗材",
                    "医疗设备",
                ],
                "keywords_en": [
                    "medical device",
                    "surgical robot",
                    "diagnostics",
                    "healthcare equipment",
                ],
            },
        },
    },

    "aerospace_defense": {
        "name": "商业航天 / 国防军工",
        "display_name": "航天 / 国防",
        "description": "商业航天、卫星、火箭、国防、军工电子、无人机和航空制造。",
        "keywords_cn": [
            "商业航天",
            "卫星",
            "火箭",
            "国防",
            "军工",
            "无人机",
            "航空制造",
        ],
        "keywords_en": [
            "space",
            "satellite",
            "rocket",
            "defense",
            "aerospace",
            "drone",
        ],
        "subthemes": {
            "commercial_space": {
                "name": "商业航天",
                "description": "火箭发射、月球经济、卫星互联网、商业航天服务。",
                "symbols": [
                    "RKLB",
                    "LUNR",
                    "ASTS",
                    "IRDM",
                    "SPIR",
                    "PL",
                    "RDW",
                ],
                "etfs": [
                    "ARKX",
                    "UFO",
                ],
                "keywords_cn": [
                    "商业航天",
                    "火箭",
                    "卫星互联网",
                    "月球",
                    "发射服务",
                ],
                "keywords_en": [
                    "commercial space",
                    "rocket",
                    "satellite internet",
                    "lunar",
                    "launch service",
                ],
            },
            "defense_primes": {
                "name": "国防主承包商",
                "description": "大型军工主承包、导弹、雷达、军机和国防预算。",
                "symbols": [
                    "LMT",
                    "RTX",
                    "NOC",
                    "GD",
                    "BA",
                    "HII",
                ],
                "etfs": [
                    "ITA",
                    "XAR",
                ],
                "keywords_cn": [
                    "国防",
                    "军工",
                    "导弹",
                    "雷达",
                    "国防预算",
                    "军机",
                ],
                "keywords_en": [
                    "defense",
                    "missile",
                    "radar",
                    "defense budget",
                    "military aircraft",
                ],
            },
            "drones_autonomous_defense": {
                "name": "无人机 / 智能军工",
                "description": "无人机、智能化作战、无人系统、军用通信。",
                "symbols": [
                    "AVAV",
                    "KTOS",
                    "PLTR",
                    "LHX",
                    "TXT",
                ],
                "etfs": [
                    "ITA",
                    "XAR",
                ],
                "keywords_cn": [
                    "无人机",
                    "无人系统",
                    "智能军工",
                    "战场AI",
                ],
                "keywords_en": [
                    "drone",
                    "unmanned system",
                    "defense AI",
                    "autonomous defense",
                ],
            },
        },
    },

    "autos_transport": {
        "name": "汽车 / 自动驾驶 / 出行",
        "display_name": "汽车 / 出行",
        "description": "电动车、传统汽车、自动驾驶、零部件、充电和出行平台。",
        "keywords_cn": [
            "汽车",
            "电动车",
            "自动驾驶",
            "零部件",
            "充电",
            "出行",
        ],
        "keywords_en": [
            "auto",
            "EV",
            "electric vehicle",
            "autonomous driving",
            "auto parts",
            "charging",
        ],
        "subthemes": {
            "ev_automakers": {
                "name": "电动车 / 整车",
                "description": "电动车整车、智能汽车和汽车销售周期。",
                "symbols": [
                    "TSLA",
                    "RIVN",
                    "LCID",
                    "GM",
                    "F",
                    "NIO",
                    "LI",
                    "XPEV",
                ],
                "etfs": [
                    "DRIV",
                    "CARZ",
                    "KARS",
                ],
                "keywords_cn": [
                    "电动车",
                    "智能汽车",
                    "汽车销量",
                    "新能源车",
                ],
                "keywords_en": [
                    "EV",
                    "electric vehicle",
                    "smart car",
                    "auto sales",
                ],
            },
            "auto_parts": {
                "name": "汽车零部件",
                "description": "零部件、热管理、座舱、动力系统和供应链。",
                "symbols": [
                    "APTV",
                    "MGA",
                    "BWA",
                    "LEA",
                    "ALV",
                    "GNTX",
                ],
                "etfs": [
                    "CARZ",
                    "DRIV",
                ],
                "keywords_cn": [
                    "汽车零部件",
                    "热管理",
                    "座舱",
                    "动力系统",
                    "供应链",
                ],
                "keywords_en": [
                    "auto parts",
                    "thermal management",
                    "cockpit",
                    "powertrain",
                    "supply chain",
                ],
            },
            "mobility_platforms": {
                "name": "出行平台",
                "description": "网约车、外卖配送、自动驾驶出行平台。",
                "symbols": [
                    "UBER",
                    "LYFT",
                    "DASH",
                    "GRAB",
                ],
                "etfs": [
                    "IYT",
                    "FDN",
                ],
                "keywords_cn": [
                    "出行平台",
                    "网约车",
                    "外卖配送",
                    "自动驾驶出租车",
                ],
                "keywords_en": [
                    "mobility",
                    "ride hailing",
                    "delivery",
                    "robotaxi",
                ],
            },
        },
    },

    "financials_fintech": {
        "name": "金融 / 交易所 / 金融科技",
        "display_name": "金融",
        "description": "银行、券商、交易所、资管、支付、金融科技和加密相关金融基础设施。",
        "keywords_cn": [
            "金融",
            "银行",
            "券商",
            "交易所",
            "资管",
            "支付",
            "金融科技",
        ],
        "keywords_en": [
            "financials",
            "bank",
            "broker",
            "exchange",
            "asset manager",
            "payment",
            "fintech",
        ],
        "subthemes": {
            "large_banks": {
                "name": "大型银行",
                "description": "利率、信贷、资本市场和经济周期驱动的大型银行。",
                "symbols": [
                    "JPM",
                    "BAC",
                    "WFC",
                    "C",
                    "GS",
                    "MS",
                ],
                "etfs": [
                    "XLF",
                    "KBE",
                ],
                "keywords_cn": [
                    "银行",
                    "信贷",
                    "净息差",
                    "金融监管",
                ],
                "keywords_en": [
                    "bank",
                    "credit",
                    "net interest margin",
                    "financial regulation",
                ],
            },
            "exchanges_data": {
                "name": "交易所 / 金融数据",
                "description": "交易所、清算、市场数据、指数和金融基础设施。",
                "symbols": [
                    "CME",
                    "ICE",
                    "NDAQ",
                    "CBOE",
                    "SPGI",
                    "MSCI",
                    "MCO",
                ],
                "etfs": [
                    "XLF",
                ],
                "keywords_cn": [
                    "交易所",
                    "清算",
                    "金融数据",
                    "指数",
                    "市场数据",
                ],
                "keywords_en": [
                    "exchange",
                    "clearing",
                    "market data",
                    "index",
                    "financial data",
                ],
            },
            "payments_fintech": {
                "name": "支付 / 金融科技",
                "description": "支付网络、数字钱包、商户服务和金融科技平台。",
                "symbols": [
                    "V",
                    "MA",
                    "PYPL",
                    "SQ",
                    "ADYEY",
                    "COIN",
                    "HOOD",
                ],
                "etfs": [
                    "FINX",
                    "ARKF",
                ],
                "keywords_cn": [
                    "支付",
                    "金融科技",
                    "数字钱包",
                    "商户服务",
                    "加密交易",
                ],
                "keywords_en": [
                    "payment",
                    "fintech",
                    "digital wallet",
                    "merchant service",
                    "crypto exchange",
                ],
            },
        },
    },

    "consumer_retail": {
        "name": "消费 / 零售",
        "display_name": "消费 / 零售",
        "description": "必选消费、可选消费、零售、餐饮、品牌和消费者支出。",
        "keywords_cn": [
            "消费",
            "零售",
            "餐饮",
            "品牌",
            "消费者支出",
            "电商",
        ],
        "keywords_en": [
            "consumer",
            "retail",
            "restaurant",
            "brand",
            "consumer spending",
            "e-commerce",
        ],
        "subthemes": {
            "consumer_staples": {
                "name": "必选消费",
                "description": "食品饮料、日化、稳定现金流消费品。",
                "symbols": [
                    "KO",
                    "PEP",
                    "PG",
                    "WMT",
                    "COST",
                    "MDLZ",
                    "CL",
                ],
                "etfs": [
                    "XLP",
                    "VDC",
                ],
                "keywords_cn": [
                    "必选消费",
                    "食品饮料",
                    "日化",
                    "防御消费",
                ],
                "keywords_en": [
                    "consumer staples",
                    "food and beverage",
                    "household products",
                    "defensive consumer",
                ],
            },
            "consumer_discretionary": {
                "name": "可选消费",
                "description": "零售、运动品牌、家装、旅游和消费升级。",
                "symbols": [
                    "AMZN",
                    "HD",
                    "LOW",
                    "NKE",
                    "SBUX",
                    "MCD",
                    "TGT",
                    "TJX",
                ],
                "etfs": [
                    "XLY",
                    "VCR",
                ],
                "keywords_cn": [
                    "可选消费",
                    "零售",
                    "运动品牌",
                    "家装",
                    "餐饮",
                ],
                "keywords_en": [
                    "consumer discretionary",
                    "retail",
                    "sportswear",
                    "home improvement",
                    "restaurant",
                ],
            },
            "ecommerce_platforms": {
                "name": "电商 / 平台消费",
                "description": "电商平台、本地生活、广告变现和平台经济。",
                "symbols": [
                    "AMZN",
                    "SHOP",
                    "MELI",
                    "BABA",
                    "PDD",
                    "JD",
                    "SE",
                    "ETSY",
                ],
                "etfs": [
                    "FDN",
                    "ONLN",
                    "EMQQ",
                ],
                "keywords_cn": [
                    "电商",
                    "平台经济",
                    "本地生活",
                    "线上零售",
                ],
                "keywords_en": [
                    "e-commerce",
                    "platform economy",
                    "online retail",
                    "marketplace",
                ],
            },
        },
    },

    "utilities_infrastructure": {
        "name": "电力 / 公用事业 / 基建",
        "display_name": "电力 / 公用",
        "description": "电力、公用事业、核电、可再生能源、电网、基建和 AI 用电需求。",
        "keywords_cn": [
            "电力",
            "公用事业",
            "核电",
            "可再生能源",
            "电网",
            "基建",
        ],
        "keywords_en": [
            "utility",
            "electricity",
            "power",
            "nuclear",
            "renewable",
            "grid",
            "infrastructure",
        ],
        "subthemes": {
            "regulated_utilities": {
                "name": "公用事业",
                "description": "稳定现金流、电力需求、利率敏感的公用事业。",
                "symbols": [
                    "NEE",
                    "DUK",
                    "SO",
                    "D",
                    "AEP",
                    "EXC",
                    "SRE",
                ],
                "etfs": [
                    "XLU",
                    "VPU",
                ],
                "keywords_cn": [
                    "公用事业",
                    "电力公司",
                    "稳定现金流",
                    "电价",
                ],
                "keywords_en": [
                    "utility",
                    "power company",
                    "electricity demand",
                    "regulated utility",
                ],
            },
            "nuclear_power": {
                "name": "核电 / 电力重估",
                "description": "核电、数据中心用电、低碳基荷电力。",
                "symbols": [
                    "CEG",
                    "VST",
                    "GEV",
                    "CCJ",
                    "SMR",
                ],
                "etfs": [
                    "XLU",
                    "URA",
                ],
                "keywords_cn": [
                    "核电",
                    "基荷电力",
                    "数据中心用电",
                    "电力重估",
                ],
                "keywords_en": [
                    "nuclear power",
                    "baseload power",
                    "datacenter electricity",
                    "power demand",
                ],
            },
            "grid_infrastructure": {
                "name": "电网 / 基建",
                "description": "电网投资、变压器、输配电、工程建设和电力设备。",
                "symbols": [
                    "ETN",
                    "PWR",
                    "EMR",
                    "HUBB",
                    "GNRC",
                    "GEV",
                ],
                "etfs": [
                    "PAVE",
                    "GRID",
                ],
                "keywords_cn": [
                    "电网",
                    "变压器",
                    "输配电",
                    "基建",
                    "电力设备",
                ],
                "keywords_en": [
                    "grid",
                    "transformer",
                    "transmission",
                    "infrastructure",
                    "electrical equipment",
                ],
            },
        },
    },

    "software_cloud_internet": {
        "name": "云计算 / 软件 / 互联网",
        "display_name": "软件 / 云",
        "description": "云计算、SaaS、网络安全、互联网平台、广告和数据软件。",
        "keywords_cn": [
            "云计算",
            "软件",
            "SaaS",
            "网络安全",
            "互联网",
            "广告",
        ],
        "keywords_en": [
            "cloud",
            "software",
            "SaaS",
            "cybersecurity",
            "internet",
            "advertising",
        ],
        "subthemes": {
            "cloud_platforms": {
                "name": "云平台",
                "description": "云计算平台、云资本开支和企业上云。",
                "symbols": [
                    "MSFT",
                    "AMZN",
                    "GOOGL",
                    "ORCL",
                    "IBM",
                ],
                "etfs": [
                    "SKYY",
                    "CLOU",
                    "QQQ",
                ],
                "keywords_cn": [
                    "云计算",
                    "云平台",
                    "云资本开支",
                    "企业上云",
                ],
                "keywords_en": [
                    "cloud",
                    "cloud platform",
                    "cloud capex",
                    "enterprise cloud",
                ],
            },
            "saas_enterprise": {
                "name": "SaaS / 企业软件",
                "description": "企业软件、订阅收入、AI 软件化和业务流程。",
                "symbols": [
                    "CRM",
                    "NOW",
                    "ADBE",
                    "WDAY",
                    "INTU",
                    "ADSK",
                    "TEAM",
                    "SNOW",
                    "DDOG",
                ],
                "etfs": [
                    "IGV",
                    "WCLD",
                ],
                "keywords_cn": [
                    "SaaS",
                    "企业软件",
                    "订阅收入",
                    "云软件",
                ],
                "keywords_en": [
                    "SaaS",
                    "enterprise software",
                    "subscription revenue",
                    "cloud software",
                ],
            },
            "cybersecurity": {
                "name": "网络安全",
                "description": "云安全、终端安全、身份安全、数据安全。",
                "symbols": [
                    "PANW",
                    "CRWD",
                    "ZS",
                    "FTNT",
                    "OKTA",
                    "S",
                    "NET",
                ],
                "etfs": [
                    "HACK",
                    "CIBR",
                ],
                "keywords_cn": [
                    "网络安全",
                    "云安全",
                    "身份安全",
                    "数据安全",
                ],
                "keywords_en": [
                    "cybersecurity",
                    "cloud security",
                    "identity security",
                    "data security",
                ],
            },
            "internet_ads": {
                "name": "互联网 / 广告",
                "description": "搜索、社交、短视频、广告、电商平台流量变现。",
                "symbols": [
                    "GOOGL",
                    "META",
                    "SNAP",
                    "PINS",
                    "RDDT",
                    "TTD",
                ],
                "etfs": [
                    "XLC",
                    "FDN",
                ],
                "keywords_cn": [
                    "互联网",
                    "广告",
                    "搜索",
                    "社交",
                    "短视频",
                ],
                "keywords_en": [
                    "internet",
                    "advertising",
                    "search",
                    "social media",
                    "short video",
                ],
            },
        },
    },

    "dividend_defensive": {
        "name": "高股息 / 防御资产",
        "display_name": "高股息 / 防御",
        "description": "红利、防御、低波、现金流、利率敏感和稳定分红资产。",
        "keywords_cn": [
            "高股息",
            "红利",
            "防御",
            "低波",
            "现金流",
            "分红",
        ],
        "keywords_en": [
            "dividend",
            "defensive",
            "low volatility",
            "cash flow",
            "yield",
        ],
        "subthemes": {
            "dividend_quality": {
                "name": "高质量红利",
                "description": "稳定分红、现金流、盈利质量和低波属性。",
                "symbols": [
                    "KO",
                    "PEP",
                    "PG",
                    "JNJ",
                    "MCD",
                    "WMT",
                    "COST",
                    "XOM",
                    "CVX",
                ],
                "etfs": [
                    "VIG",
                    "SCHD",
                    "DVY",
                    "HDV",
                ],
                "keywords_cn": [
                    "高股息",
                    "红利",
                    "现金流",
                    "稳定分红",
                    "低波",
                ],
                "keywords_en": [
                    "dividend",
                    "yield",
                    "cash flow",
                    "stable dividend",
                    "low volatility",
                ],
            },
            "defensive_sectors": {
                "name": "防御行业",
                "description": "公用事业、必选消费、医疗等防御行业。",
                "symbols": [
                    "XLU",
                    "XLP",
                    "XLV",
                    "VZ",
                    "T",
                    "SO",
                    "DUK",
                    "PG",
                    "KO",
                ],
                "etfs": [
                    "XLU",
                    "XLP",
                    "XLV",
                    "USMV",
                    "SPLV",
                ],
                "keywords_cn": [
                    "防御行业",
                    "低波",
                    "必选消费",
                    "公用事业",
                    "医疗防御",
                ],
                "keywords_en": [
                    "defensive sector",
                    "low volatility",
                    "consumer staples",
                    "utilities",
                    "healthcare defensive",
                ],
            },
        },
    },

    "crypto_digital_assets": {
        "name": "加密资产 / 数字金融",
        "display_name": "加密 / 数字金融",
        "description": "比特币、加密交易所、矿机、稳定币、数字金融基础设施。",
        "keywords_cn": [
            "加密资产",
            "比特币",
            "以太坊",
            "稳定币",
            "矿机",
            "数字金融",
        ],
        "keywords_en": [
            "crypto",
            "bitcoin",
            "ethereum",
            "stablecoin",
            "miner",
            "digital assets",
        ],
        "subthemes": {
            "bitcoin_crypto_beta": {
                "name": "比特币 / 加密 Beta",
                "description": "比特币价格、加密资产风险偏好和 ETF 资金。",
                "symbols": [
                    "BTC-USD",
                    "IBIT",
                    "FBTC",
                    "GBTC",
                    "COIN",
                    "MSTR",
                ],
                "etfs": [
                    "IBIT",
                    "FBTC",
                    "BITO",
                ],
                "keywords_cn": [
                    "比特币",
                    "加密资产",
                    "现货ETF",
                    "数字资产",
                ],
                "keywords_en": [
                    "bitcoin",
                    "crypto",
                    "spot ETF",
                    "digital assets",
                ],
            },
            "crypto_infrastructure": {
                "name": "加密基础设施",
                "description": "交易所、矿机、托管、支付和链上基础设施。",
                "symbols": [
                    "COIN",
                    "MARA",
                    "RIOT",
                    "CLSK",
                    "HOOD",
                    "SQ",
                ],
                "etfs": [
                    "BLOK",
                    "BITQ",
                ],
                "keywords_cn": [
                    "加密交易所",
                    "矿机",
                    "挖矿",
                    "稳定币",
                    "链上",
                ],
                "keywords_en": [
                    "crypto exchange",
                    "miner",
                    "mining",
                    "stablecoin",
                    "on-chain",
                ],
            },
        },
    },
}


# ============================================================
# 基础读取
# ============================================================

def get_theme_tree() -> Dict[str, Dict[str, Any]]:
    return deepcopy(THEME_UNIVERSE)


def get_major_theme_ids() -> List[str]:
    return list(THEME_UNIVERSE.keys())


def get_major_themes() -> List[Dict[str, Any]]:
    rows = []

    for theme_id, theme in THEME_UNIVERSE.items():
        rows.append(
            {
                "theme_id": theme_id,
                "name": theme.get("name"),
                "display_name": theme.get("display_name", theme.get("name")),
                "description": theme.get("description"),
                "subtheme_count": len(theme.get("subthemes", {})),
                "symbol_count": len(get_symbols_for_major_theme(theme_id)),
                "etfs": get_etfs_for_major_theme(theme_id),
            }
        )

    return rows


def get_subthemes(major_theme_id: str) -> List[Dict[str, Any]]:
    theme = THEME_UNIVERSE.get(major_theme_id, {})
    subthemes = theme.get("subthemes", {})

    rows = []

    for subtheme_id, subtheme in subthemes.items():
        rows.append(
            {
                "major_theme_id": major_theme_id,
                "subtheme_id": subtheme_id,
                "name": subtheme.get("name"),
                "description": subtheme.get("description"),
                "symbols": list(subtheme.get("symbols", [])),
                "etfs": list(subtheme.get("etfs", [])),
                "keywords_cn": list(subtheme.get("keywords_cn", [])),
                "keywords_en": list(subtheme.get("keywords_en", [])),
            }
        )

    return rows


def get_subtheme_detail(
    major_theme_id: str,
    subtheme_id: str,
) -> Optional[Dict[str, Any]]:
    theme = THEME_UNIVERSE.get(major_theme_id, {})
    subtheme = theme.get("subthemes", {}).get(subtheme_id)

    if not subtheme:
        return None

    return {
        "major_theme_id": major_theme_id,
        "major_theme_name": theme.get("name"),
        "subtheme_id": subtheme_id,
        **deepcopy(subtheme),
    }


def unique_list(values: List[str]) -> List[str]:
    seen = set()
    output = []

    for value in values:
        clean_value = str(value or "").strip().upper()

        if not clean_value:
            continue

        if clean_value in seen:
            continue

        seen.add(clean_value)
        output.append(clean_value)

    return output


def get_symbols_for_major_theme(major_theme_id: str) -> List[str]:
    theme = THEME_UNIVERSE.get(major_theme_id, {})
    symbols = []

    for subtheme in theme.get("subthemes", {}).values():
        symbols.extend(subtheme.get("symbols", []))

    return unique_list(symbols)


def get_etfs_for_major_theme(major_theme_id: str) -> List[str]:
    theme = THEME_UNIVERSE.get(major_theme_id, {})
    etfs = []

    for subtheme in theme.get("subthemes", {}).values():
        etfs.extend(subtheme.get("etfs", []))

    return unique_list(etfs)


def get_all_symbols() -> List[str]:
    symbols = []

    for major_theme_id in THEME_UNIVERSE:
        symbols.extend(get_symbols_for_major_theme(major_theme_id))

    return unique_list(symbols)


def get_all_etfs() -> List[str]:
    etfs = []

    for major_theme_id in THEME_UNIVERSE:
        etfs.extend(get_etfs_for_major_theme(major_theme_id))

    return unique_list(etfs)


def flatten_subthemes() -> List[Dict[str, Any]]:
    rows = []

    for major_theme_id, theme in THEME_UNIVERSE.items():
        for subtheme_id, subtheme in theme.get("subthemes", {}).items():
            rows.append(
                {
                    "major_theme_id": major_theme_id,
                    "major_theme_name": theme.get("name"),
                    "major_display_name": theme.get("display_name", theme.get("name")),
                    "subtheme_id": subtheme_id,
                    "subtheme_name": subtheme.get("name"),
                    "description": subtheme.get("description"),
                    "symbols": list(subtheme.get("symbols", [])),
                    "etfs": list(subtheme.get("etfs", [])),
                    "keywords_cn": list(subtheme.get("keywords_cn", [])),
                    "keywords_en": list(subtheme.get("keywords_en", [])),
                }
            )

    return rows


# ============================================================
# 股票反查主题
# ============================================================

def find_symbol_themes(symbol: str) -> List[Dict[str, Any]]:
    clean_symbol = str(symbol or "").strip().upper()

    if not clean_symbol:
        return []

    matches = []

    for row in flatten_subthemes():
        symbols = unique_list(row.get("symbols", []))
        etfs = unique_list(row.get("etfs", []))

        if clean_symbol not in symbols and clean_symbol not in etfs:
            continue

        matches.append(
            {
                "symbol": clean_symbol,
                "major_theme_id": row["major_theme_id"],
                "major_theme_name": row["major_theme_name"],
                "major_display_name": row["major_display_name"],
                "subtheme_id": row["subtheme_id"],
                "subtheme_name": row["subtheme_name"],
                "match_type": "etf" if clean_symbol in etfs else "stock",
            }
        )

    return matches


def build_symbol_theme_index() -> Dict[str, List[Dict[str, Any]]]:
    index: Dict[str, List[Dict[str, Any]]] = {}

    for symbol in get_all_symbols() + get_all_etfs():
        index[symbol] = find_symbol_themes(symbol)

    return index


# ============================================================
# 资讯文本粗分类
# ============================================================

POSITIVE_KEYWORDS_CN = [
    "利好",
    "上涨",
    "涨价",
    "超预期",
    "订单增加",
    "供给收缩",
    "供应扰动",
    "获批",
    "中标",
    "需求增长",
    "资本开支增加",
    "库存下降",
    "利润改善",
]

NEGATIVE_KEYWORDS_CN = [
    "利空",
    "下跌",
    "降价",
    "不及预期",
    "订单减少",
    "需求疲弱",
    "库存上升",
    "亏损",
    "监管",
    "制裁",
    "事故",
    "召回",
    "利润下滑",
]

POSITIVE_KEYWORDS_EN = [
    "beat",
    "raise guidance",
    "approval",
    "surge",
    "shortage",
    "supply disruption",
    "strong demand",
    "order growth",
    "capex increase",
    "inventory draw",
]

NEGATIVE_KEYWORDS_EN = [
    "miss",
    "cut guidance",
    "decline",
    "weak demand",
    "oversupply",
    "inventory build",
    "regulation",
    "sanction",
    "recall",
    "loss",
]


def normalize_text(text: str) -> str:
    return str(text or "").strip().lower()


def keyword_hit_score(text: str, keywords: List[str]) -> int:
    normalized = normalize_text(text)
    score = 0

    for keyword in keywords:
        clean_keyword = normalize_text(keyword)

        if clean_keyword and clean_keyword in normalized:
            score += 1

    return score


def estimate_event_direction_score(text: str) -> Dict[str, Any]:
    positive_hits = (
        keyword_hit_score(text, POSITIVE_KEYWORDS_CN)
        + keyword_hit_score(text, POSITIVE_KEYWORDS_EN)
    )

    negative_hits = (
        keyword_hit_score(text, NEGATIVE_KEYWORDS_CN)
        + keyword_hit_score(text, NEGATIVE_KEYWORDS_EN)
    )

    raw_score = positive_hits - negative_hits

    if raw_score > 0:
        direction = "利好"
    elif raw_score < 0:
        direction = "利空"
    else:
        direction = "中性"

    return {
        "direction": direction,
        "raw_direction_score": raw_score,
        "positive_hits": positive_hits,
        "negative_hits": negative_hits,
    }


def classify_event_text(text: str, max_results: int = 5) -> List[Dict[str, Any]]:
    """
    基于关键词把资讯文本粗分到主题。
    后续可以在此基础上接入 AI 分类，但规则分类仍应保留，
    方便复盘和解释。
    """
    normalized = normalize_text(text)
    direction_info = estimate_event_direction_score(text)

    candidates = []

    for major_theme_id, theme in THEME_UNIVERSE.items():
        major_score = 0
        major_score += keyword_hit_score(normalized, theme.get("keywords_cn", []))
        major_score += keyword_hit_score(normalized, theme.get("keywords_en", []))

        for subtheme_id, subtheme in theme.get("subthemes", {}).items():
            sub_score = major_score
            sub_score += keyword_hit_score(normalized, subtheme.get("keywords_cn", []))
            sub_score += keyword_hit_score(normalized, subtheme.get("keywords_en", []))

            if sub_score <= 0:
                continue

            estimated_event_score = sub_score * 2 + direction_info["raw_direction_score"]

            candidates.append(
                {
                    "major_theme_id": major_theme_id,
                    "major_theme_name": theme.get("name"),
                    "major_display_name": theme.get("display_name", theme.get("name")),
                    "subtheme_id": subtheme_id,
                    "subtheme_name": subtheme.get("name"),
                    "matched_keyword_score": sub_score,
                    "estimated_direction": direction_info["direction"],
                    "estimated_event_score": estimated_event_score,
                    "affected_symbols": list(subtheme.get("symbols", [])),
                    "affected_etfs": list(subtheme.get("etfs", [])),
                    "classification_method": "keyword_rules_v1",
                }
            )

    candidates.sort(
        key=lambda item: (
            item["matched_keyword_score"],
            abs(item["estimated_event_score"]),
        ),
        reverse=True,
    )

    return candidates[:max(1, max_results)]


def build_event_scoring_template(text: str) -> Dict[str, Any]:
    candidates = classify_event_text(text, max_results=5)
    direction_info = estimate_event_direction_score(text)

    best = candidates[0] if candidates else None

    return {
        "ok": True,
        "module": "theme_universe",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "input_text": text,
        "direction": direction_info["direction"],
        "direction_detail": direction_info,
        "best_match": best,
        "candidates": candidates,
        "scoring_formula_hint": "事件分 = 方向 × 持续性 × 可信度 + 超预期修正 - 已反映折扣 + 盈利/估值影响",
        "note": "当前为规则关键词粗分类。后续可接入 AI 做行业链条识别，但最终评分仍建议保留规则解释。",
    }


# ============================================================
# 热力图辅助
# ============================================================

def heatmap_bucket(score: float) -> Dict[str, Any]:
    """
    前端蓝白热力图可以用这个分桶。
    这里只返回语义，不直接绑定 CSS。
    """
    value = float(score or 0)

    if value >= 85:
        return {
            "bucket": "very_hot",
            "label": "极强",
            "blue_level": 5,
        }

    if value >= 70:
        return {
            "bucket": "hot",
            "label": "强",
            "blue_level": 4,
        }

    if value >= 55:
        return {
            "bucket": "warm",
            "label": "偏强",
            "blue_level": 3,
        }

    if value >= 40:
        return {
            "bucket": "neutral",
            "label": "中性",
            "blue_level": 2,
        }

    if value >= 20:
        return {
            "bucket": "cold",
            "label": "偏弱",
            "blue_level": 1,
        }

    return {
        "bucket": "very_cold",
        "label": "弱",
        "blue_level": 0,
    }


# ============================================================
# 校验与导出
# ============================================================

def validate_theme_universe() -> Dict[str, Any]:
    errors = []
    major_count = len(THEME_UNIVERSE)
    subtheme_count = 0

    for major_theme_id, theme in THEME_UNIVERSE.items():
        if not theme.get("name"):
            errors.append(f"{major_theme_id}: missing name")

        subthemes = theme.get("subthemes", {})

        if not isinstance(subthemes, dict) or not subthemes:
            errors.append(f"{major_theme_id}: missing subthemes")
            continue

        for subtheme_id, subtheme in subthemes.items():
            subtheme_count += 1

            if not subtheme.get("name"):
                errors.append(f"{major_theme_id}/{subtheme_id}: missing name")

            if not subtheme.get("symbols"):
                errors.append(f"{major_theme_id}/{subtheme_id}: missing symbols")

    return {
        "ok": len(errors) == 0,
        "module_version": MODULE_VERSION,
        "major_theme_count": major_count,
        "subtheme_count": subtheme_count,
        "symbol_count": len(get_all_symbols()),
        "etf_count": len(get_all_etfs()),
        "errors": errors,
    }


def export_theme_universe_json(path: str) -> Dict[str, Any]:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "module": "theme_universe",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "validation": validate_theme_universe(),
        "major_themes": get_major_themes(),
        "subthemes": flatten_subthemes(),
        "symbol_theme_index": build_symbol_theme_index(),
        "theme_tree": get_theme_tree(),
    }

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    return {
        "ok": True,
        "file": str(output_path),
        "major_theme_count": len(get_major_themes()),
        "subtheme_count": len(flatten_subthemes()),
        "symbol_count": len(get_all_symbols()),
    }


def get_theme_universe_snapshot() -> Dict[str, Any]:
    return {
        "ok": True,
        "module": "theme_universe",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "validation": validate_theme_universe(),
        "major_themes": get_major_themes(),
        "subthemes": flatten_subthemes(),
        "symbol_count": len(get_all_symbols()),
        "etf_count": len(get_all_etfs()),
    }


# ============================================================
# 独立运行测试
# ============================================================

def main() -> None:
    snapshot = get_theme_universe_snapshot()

    print(json.dumps(snapshot["validation"], ensure_ascii=False, indent=2))
    print()
    print(f"大行业数量：{len(snapshot['major_themes'])}")
    print(f"细分主题数量：{len(snapshot['subthemes'])}")
    print(f"股票数量：{snapshot['symbol_count']}")
    print(f"ETF 数量：{snapshot['etf_count']}")
    print()

    demo_text = "利好：有色金属：铜价上涨，供应扰动加剧，铜矿企业盈利预期改善。"
    print("示例资讯分类：")
    print(json.dumps(build_event_scoring_template(demo_text), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
