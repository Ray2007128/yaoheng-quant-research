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
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional


MODULE_VERSION = "1.2.0"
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
# 全板块代表股补强层
#
# 目的：
# 1. 保留原有 THEME_UNIVERSE 主结构。
# 2. 通过补丁方式为每个细分板块补充核心代表股、ETF 和关键词。
# 3. 避免类似 SPCX 已在 Alpaca 行情池中、但主题体系未归类的问题。
# 4. core_symbols 用于后续主题覆盖审计判断“核心代表股是否缺失”。
#
# 注意：
# - 这里不删除原有 symbols。
# - 一个股票可以属于多个主题，例如 VRT、AVGO、COIN、CEG。
# - 新上市或高热度代表股可以先纳入 core_symbols，再由覆盖审计提示历史不足。
# ============================================================

REPRESENTATIVE_THEME_PATCHES: Dict[str, Dict[str, Dict[str, Any]]] = {
    "ai_technology": {
        "ai_compute": {
            "core_symbols": [
                "NVDA",
                "AMD",
                "AVGO",
                "MRVL",
                "ARM",
                "SMCI",
                "DELL",
            ],
            "symbols": [
                "NVDA",
                "AMD",
                "AVGO",
                "MRVL",
                "ARM",
                "SMCI",
                "DELL",
                "HPE",
                "MU",
                "TSM",
                "ASML",
            ],
            "keywords_en": [
                "GPU",
                "AI accelerator",
                "ASIC",
                "AI cluster",
                "inference",
                "training",
                "Blackwell",
                "CUDA",
            ],
            "keywords_cn": [
                "AI算力",
                "GPU集群",
                "ASIC",
                "推理算力",
                "训练算力",
            ],
        },
        "datacenter_power_cooling": {
            "core_symbols": [
                "VRT",
                "ETN",
                "PWR",
                "CEG",
                "VST",
                "GEV",
            ],
            "symbols": [
                "VRT",
                "ETN",
                "PWR",
                "CEG",
                "VST",
                "GEV",
                "NEE",
                "DUK",
                "SO",
                "HUBB",
                "EMR",
                "DLR",
                "EQIX",
                "ANET",
            ],
            "keywords_en": [
                "AI power demand",
                "datacenter electricity",
                "power equipment",
                "transformer",
                "cooling infrastructure",
            ],
            "keywords_cn": [
                "AI用电",
                "数据中心用电",
                "电力设备",
                "变压器",
                "液冷基础设施",
            ],
        },
        "optical_networking": {
            "core_symbols": [
                "ANET",
                "AVGO",
                "MRVL",
                "COHR",
                "CIEN",
            ],
            "symbols": [
                "ANET",
                "AVGO",
                "MRVL",
                "COHR",
                "CIEN",
                "LITE",
                "CSCO",
                "JNPR",
            ],
            "keywords_en": [
                "AI networking",
                "800G",
                "1.6T",
                "optical interconnect",
                "Ethernet switch",
            ],
            "keywords_cn": [
                "AI网络",
                "800G",
                "1.6T",
                "光互联",
                "以太网交换机",
            ],
        },
        "edge_ai_devices": {
            "core_symbols": [
                "AAPL",
                "QCOM",
                "MSFT",
                "GOOGL",
                "META",
            ],
            "symbols": [
                "AAPL",
                "QCOM",
                "MSFT",
                "GOOGL",
                "META",
                "SNAP",
                "HPQ",
                "DELL",
                "ARM",
                "ON",
                "NXPI",
            ],
            "keywords_en": [
                "on-device AI",
                "AI smartphone",
                "AI laptop",
                "wearable AI",
            ],
            "keywords_cn": [
                "端侧大模型",
                "AI手机",
                "AI电脑",
                "AI可穿戴",
            ],
        },
        "ai_applications": {
            "core_symbols": [
                "MSFT",
                "GOOGL",
                "META",
                "AMZN",
                "PLTR",
                "CRM",
                "NOW",
            ],
            "symbols": [
                "MSFT",
                "GOOGL",
                "META",
                "AMZN",
                "PLTR",
                "CRM",
                "NOW",
                "ADBE",
                "SNOW",
                "DDOG",
                "NET",
                "ORCL",
                "MDB",
            ],
            "keywords_en": [
                "AI agent",
                "enterprise AI",
                "copilot",
                "AI monetization",
            ],
            "keywords_cn": [
                "AI Agent",
                "企业AI",
                "Copilot",
                "AI商业化",
            ],
        },
        "robotics_autonomy": {
            "core_symbols": [
                "TSLA",
                "ISRG",
                "ROK",
                "TER",
                "MBLY",
                "AUR",
            ],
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
                "IRBT",
                "PATH",
            ],
            "keywords_en": [
                "robotaxi",
                "humanoid",
                "Optimus",
                "factory automation",
            ],
            "keywords_cn": [
                "Robotaxi",
                "人形机器人",
                "Optimus",
                "工厂自动化",
            ],
        },
    },

    "semiconductors_electronics": {
        "chip_design": {
            "core_symbols": [
                "NVDA",
                "AMD",
                "AVGO",
                "QCOM",
                "MRVL",
                "TXN",
                "ADI",
                "NXPI",
            ],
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
                "ARM",
                "ON",
                "MPWR",
            ],
            "keywords_en": [
                "ASIC",
                "AI ASIC",
                "custom silicon",
                "network chip",
                "analog semiconductor",
            ],
            "keywords_cn": [
                "AI ASIC",
                "定制芯片",
                "网络芯片",
                "模拟半导体",
            ],
        },
        "foundry_manufacturing": {
            "core_symbols": [
                "TSM",
                "INTC",
                "GFS",
                "UMC",
            ],
            "symbols": [
                "TSM",
                "INTC",
                "UMC",
                "GFS",
                "ASX",
                "SMH",
                "SOXX",
            ],
            "keywords_en": [
                "foundry capacity",
                "advanced node",
                "CoWoS",
                "chip manufacturing",
            ],
            "keywords_cn": [
                "晶圆产能",
                "先进制程",
                "CoWoS",
                "芯片制造",
            ],
        },
        "semicap_equipment": {
            "core_symbols": [
                "ASML",
                "AMAT",
                "LRCX",
                "KLAC",
            ],
            "symbols": [
                "ASML",
                "AMAT",
                "LRCX",
                "KLAC",
                "TER",
                "ACLS",
                "ONTO",
                "MKSI",
            ],
            "keywords_en": [
                "EUV",
                "semicap",
                "wafer fab equipment",
                "inspection equipment",
            ],
            "keywords_cn": [
                "EUV",
                "半导体资本开支",
                "晶圆厂设备",
                "检测设备",
            ],
        },
        "memory_storage": {
            "core_symbols": [
                "MU",
                "WDC",
                "STX",
            ],
            "symbols": [
                "MU",
                "WDC",
                "STX",
                "SIMO",
                "NVDA",
                "AVGO",
            ],
            "keywords_en": [
                "HBM",
                "DRAM pricing",
                "NAND pricing",
                "AI memory",
            ],
            "keywords_cn": [
                "HBM",
                "DRAM涨价",
                "NAND涨价",
                "AI存储",
            ],
        },
        "materials_packaging": {
            "core_symbols": [
                "ENTG",
                "AMKR",
                "COHR",
                "TSM",
            ],
            "symbols": [
                "ENTG",
                "COHR",
                "AMKR",
                "TSM",
                "ASX",
                "CCMP",
                "ACLS",
            ],
            "keywords_en": [
                "advanced packaging",
                "CoWoS",
                "HBM packaging",
                "semiconductor chemicals",
            ],
            "keywords_cn": [
                "先进封装",
                "CoWoS",
                "HBM封装",
                "半导体化学品",
            ],
        },
    },

    "resources_metals": {
        "copper": {
            "core_symbols": [
                "FCX",
                "SCCO",
                "TECK",
                "BHP",
                "RIO",
            ],
            "symbols": [
                "FCX",
                "SCCO",
                "TECK",
                "BHP",
                "RIO",
                "HBM",
                "COPX",
                "CPER",
            ],
            "keywords_en": [
                "copper deficit",
                "grid copper demand",
                "AI power copper",
            ],
            "keywords_cn": [
                "铜短缺",
                "电网铜需求",
                "AI电力铜需求",
            ],
        },
        "gold": {
            "core_symbols": [
                "GLD",
                "NEM",
                "GOLD",
                "AEM",
            ],
            "symbols": [
                "NEM",
                "GOLD",
                "AEM",
                "AU",
                "GFI",
                "KGC",
                "GLD",
                "IAU",
                "GDX",
                "GDXJ",
            ],
            "keywords_en": [
                "gold ETF inflow",
                "central bank gold",
                "real rates",
            ],
            "keywords_cn": [
                "黄金ETF流入",
                "央行购金",
                "实际利率",
            ],
        },
        "silver": {
            "core_symbols": [
                "SLV",
                "PAAS",
                "AG",
                "HL",
            ],
            "symbols": [
                "PAAS",
                "AG",
                "HL",
                "SLV",
                "SIL",
                "GDX",
            ],
            "keywords_en": [
                "silver industrial demand",
                "solar silver",
            ],
            "keywords_cn": [
                "白银工业需求",
                "光伏白银",
            ],
        },
        "aluminum": {
            "core_symbols": [
                "AA",
                "CENX",
                "RIO",
            ],
            "symbols": [
                "AA",
                "CENX",
                "RIO",
                "BHP",
                "DBB",
            ],
            "keywords_en": [
                "aluminum smelter",
                "power cost",
                "aluminum supply",
            ],
            "keywords_cn": [
                "电解铝",
                "电力成本",
                "铝供应",
            ],
        },
        "lithium_battery_metals": {
            "core_symbols": [
                "ALB",
                "SQM",
                "LAC",
                "LIT",
            ],
            "symbols": [
                "ALB",
                "SQM",
                "LAC",
                "PLL",
                "LIT",
                "BATT",
                "TSLA",
            ],
            "keywords_en": [
                "battery metal",
                "lithium carbonate",
                "EV battery demand",
            ],
            "keywords_cn": [
                "电池金属",
                "碳酸锂",
                "电动车电池需求",
            ],
        },
        "rare_earth": {
            "core_symbols": [
                "MP",
                "REMX",
            ],
            "symbols": [
                "MP",
                "REMX",
                "LIT",
            ],
            "keywords_en": [
                "rare earth magnet",
                "critical minerals security",
            ],
            "keywords_cn": [
                "稀土永磁",
                "关键矿产安全",
            ],
        },
        "iron_ore_steel": {
            "core_symbols": [
                "RIO",
                "BHP",
                "VALE",
                "NUE",
                "STLD",
            ],
            "symbols": [
                "RIO",
                "BHP",
                "VALE",
                "NUE",
                "STLD",
                "X",
                "CLF",
                "SLX",
            ],
            "keywords_en": [
                "steel demand",
                "iron ore price",
                "infrastructure steel",
            ],
            "keywords_cn": [
                "钢铁需求",
                "铁矿石价格",
                "基建钢材",
            ],
        },
        "uranium_nuclear": {
            "core_symbols": [
                "CCJ",
                "URA",
                "URNM",
                "UEC",
            ],
            "symbols": [
                "CCJ",
                "UUUU",
                "NXE",
                "UEC",
                "URA",
                "URNM",
                "SMR",
                "CEG",
            ],
            "keywords_en": [
                "uranium price",
                "nuclear restart",
                "small modular reactor",
            ],
            "keywords_cn": [
                "铀价",
                "核电重启",
                "小型模块化反应堆",
            ],
        },
    },

    "energy_chemicals": {
        "integrated_oil": {
            "core_symbols": [
                "XOM",
                "CVX",
                "COP",
            ],
            "symbols": [
                "XOM",
                "CVX",
                "SHEL",
                "BP",
                "TTE",
                "COP",
                "OXY",
                "EOG",
                "XLE",
            ],
            "keywords_en": [
                "oil major",
                "upstream margin",
                "crude supply",
            ],
            "keywords_cn": [
                "石油巨头",
                "上游利润",
                "原油供应",
            ],
        },
        "oilfield_services": {
            "core_symbols": [
                "SLB",
                "HAL",
                "BKR",
            ],
            "symbols": [
                "SLB",
                "HAL",
                "BKR",
                "NOV",
                "OIH",
                "XES",
            ],
            "keywords_en": [
                "oilfield capex",
                "drilling activity",
                "offshore oil",
            ],
            "keywords_cn": [
                "油服资本开支",
                "钻井活动",
                "海上油气",
            ],
        },
        "lng_natural_gas": {
            "core_symbols": [
                "LNG",
                "EQT",
                "WMB",
                "KMI",
            ],
            "symbols": [
                "LNG",
                "CHK",
                "EQT",
                "WMB",
                "KMI",
                "TRGP",
                "UNG",
                "FCG",
            ],
            "keywords_en": [
                "LNG export",
                "natural gas demand",
                "gas-fired power",
            ],
            "keywords_cn": [
                "LNG出口",
                "天然气需求",
                "燃气发电",
            ],
        },
        "chemicals": {
            "core_symbols": [
                "LIN",
                "APD",
                "DOW",
                "DD",
            ],
            "symbols": [
                "DOW",
                "DD",
                "LYB",
                "CE",
                "APD",
                "LIN",
                "SHW",
                "ECL",
                "XLB",
            ],
            "keywords_en": [
                "specialty chemical",
                "industrial gas",
                "chemical cycle",
            ],
            "keywords_cn": [
                "特种化学品",
                "工业气体",
                "化工周期",
            ],
        },
    },

    "healthcare_biotech": {
        "large_pharma": {
            "core_symbols": [
                "LLY",
                "NVO",
                "MRK",
                "PFE",
                "JNJ",
                "ABBV",
            ],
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
                "XLV",
            ],
            "keywords_en": [
                "drug launch",
                "pipeline readout",
                "patent cliff",
            ],
            "keywords_cn": [
                "药品上市",
                "管线读出",
                "专利悬崖",
            ],
        },
        "glp1_obesity": {
            "core_symbols": [
                "LLY",
                "NVO",
                "VKTX",
            ],
            "symbols": [
                "LLY",
                "NVO",
                "VKTX",
                "ALT",
                "AMGN",
                "ROIV",
            ],
            "keywords_en": [
                "GLP-1 supply",
                "obesity market",
                "weight loss therapy",
            ],
            "keywords_cn": [
                "GLP-1供给",
                "肥胖症市场",
                "减重疗法",
            ],
        },
        "oncology_biotech": {
            "core_symbols": [
                "REGN",
                "VRTX",
                "MRNA",
                "BNTX",
                "XBI",
            ],
            "symbols": [
                "REGN",
                "VRTX",
                "MRNA",
                "BNTX",
                "EXEL",
                "HALO",
                "IONS",
                "CRSP",
                "BEAM",
                "NTLA",
                "IBB",
                "XBI",
            ],
            "keywords_en": [
                "oncology readout",
                "ADC deal",
                "gene editing",
                "biotech rally",
            ],
            "keywords_cn": [
                "肿瘤数据",
                "ADC交易",
                "基因编辑",
                "生物科技反弹",
            ],
        },
        "cxo_cdmo_tools": {
            "core_symbols": [
                "TMO",
                "DHR",
                "A",
                "IQV",
            ],
            "symbols": [
                "TMO",
                "DHR",
                "A",
                "IQV",
                "CRL",
                "WST",
                "ILMN",
                "TECH",
            ],
            "keywords_en": [
                "biopharma funding",
                "lab equipment demand",
                "outsourcing recovery",
            ],
            "keywords_cn": [
                "生物医药融资",
                "实验室设备需求",
                "外包需求恢复",
            ],
        },
        "medical_devices": {
            "core_symbols": [
                "ISRG",
                "SYK",
                "MDT",
                "ABT",
                "BSX",
            ],
            "symbols": [
                "ISRG",
                "SYK",
                "MDT",
                "ABT",
                "BSX",
                "EW",
                "DXCM",
                "IHI",
            ],
            "keywords_en": [
                "surgical robot",
                "medtech innovation",
                "diagnostics device",
            ],
            "keywords_cn": [
                "手术机器人",
                "医疗科技创新",
                "诊断设备",
            ],
        },
    },

    "aerospace_defense": {
        "commercial_space": {
            "core_symbols": [
                "SPCX",
                "RKLB",
                "ASTS",
                "LUNR",
                "PL",
                "IRDM",
            ],
            "symbols": [
                "SPCX",
                "RKLB",
                "LUNR",
                "ASTS",
                "IRDM",
                "SPIR",
                "PL",
                "RDW",
                "SATL",
                "BKSY",
                "UFO",
                "ARKX",
            ],
            "keywords_cn": [
                "SpaceX",
                "星链",
                "猎鹰火箭",
                "龙飞船",
                "可回收火箭",
                "卫星互联网",
                "商业发射",
            ],
            "keywords_en": [
                "SpaceX",
                "Starlink",
                "Falcon",
                "Dragon",
                "reusable rocket",
                "satellite internet",
                "commercial launch",
                "space IPO",
                "launch cadence",
            ],
        },
        "defense_primes": {
            "core_symbols": [
                "LMT",
                "RTX",
                "NOC",
                "GD",
                "BA",
            ],
            "symbols": [
                "LMT",
                "RTX",
                "NOC",
                "GD",
                "BA",
                "HII",
                "LHX",
                "ITA",
                "XAR",
            ],
            "keywords_en": [
                "defense spending",
                "missile defense",
                "munitions",
                "fighter jet",
            ],
            "keywords_cn": [
                "国防开支",
                "导弹防御",
                "弹药",
                "战斗机",
            ],
        },
        "drones_autonomous_defense": {
            "core_symbols": [
                "AVAV",
                "KTOS",
                "PLTR",
                "LHX",
            ],
            "symbols": [
                "AVAV",
                "KTOS",
                "PLTR",
                "LHX",
                "TXT",
                "ACHR",
                "JOBY",
            ],
            "keywords_en": [
                "drone warfare",
                "autonomous weapon",
                "defense AI",
                "counter-drone",
            ],
            "keywords_cn": [
                "无人机作战",
                "自主武器",
                "军工AI",
                "反无人机",
            ],
        },
    },

    "autos_transport": {
        "ev_automakers": {
            "core_symbols": [
                "TSLA",
                "RIVN",
                "GM",
                "F",
            ],
            "symbols": [
                "TSLA",
                "RIVN",
                "LCID",
                "GM",
                "F",
                "NIO",
                "LI",
                "XPEV",
                "BYDDY",
            ],
            "keywords_en": [
                "EV delivery",
                "battery cost",
                "vehicle margin",
            ],
            "keywords_cn": [
                "电动车交付",
                "电池成本",
                "整车毛利率",
            ],
        },
        "auto_parts": {
            "core_symbols": [
                "APTV",
                "MGA",
                "BWA",
                "ON",
                "NXPI",
            ],
            "symbols": [
                "APTV",
                "MGA",
                "BWA",
                "LEA",
                "ALV",
                "GNTX",
                "ON",
                "NXPI",
                "MBLY",
            ],
            "keywords_en": [
                "ADAS",
                "auto semiconductor",
                "EV powertrain",
            ],
            "keywords_cn": [
                "辅助驾驶",
                "汽车半导体",
                "电动车动力系统",
            ],
        },
        "mobility_platforms": {
            "core_symbols": [
                "UBER",
                "LYFT",
                "DASH",
            ],
            "symbols": [
                "UBER",
                "LYFT",
                "DASH",
                "GRAB",
                "AUR",
                "MBLY",
            ],
            "keywords_en": [
                "robotaxi",
                "ride hailing demand",
                "delivery demand",
            ],
            "keywords_cn": [
                "无人出租车",
                "网约车需求",
                "配送需求",
            ],
        },
    },

    "financials_fintech": {
        "large_banks": {
            "core_symbols": [
                "JPM",
                "BAC",
                "WFC",
                "C",
                "GS",
                "MS",
            ],
            "symbols": [
                "JPM",
                "BAC",
                "WFC",
                "C",
                "GS",
                "MS",
                "USB",
                "PNC",
                "KRE",
                "KBE",
            ],
            "keywords_en": [
                "credit cycle",
                "investment banking",
                "net interest income",
            ],
            "keywords_cn": [
                "信贷周期",
                "投行业务",
                "净利息收入",
            ],
        },
        "exchanges_data": {
            "core_symbols": [
                "CME",
                "ICE",
                "NDAQ",
                "CBOE",
                "SPGI",
                "MSCI",
            ],
            "symbols": [
                "CME",
                "ICE",
                "NDAQ",
                "CBOE",
                "SPGI",
                "MSCI",
                "MCO",
                "FDS",
            ],
            "keywords_en": [
                "market data revenue",
                "clearing volume",
                "index licensing",
            ],
            "keywords_cn": [
                "市场数据收入",
                "清算量",
                "指数授权",
            ],
        },
        "payments_fintech": {
            "core_symbols": [
                "V",
                "MA",
                "PYPL",
                "SQ",
                "COIN",
                "HOOD",
            ],
            "symbols": [
                "V",
                "MA",
                "PYPL",
                "SQ",
                "ADYEY",
                "COIN",
                "HOOD",
                "AFRM",
                "SOFI",
            ],
            "keywords_en": [
                "payment volume",
                "crypto trading",
                "retail brokerage",
                "digital wallet",
            ],
            "keywords_cn": [
                "支付交易额",
                "加密交易",
                "零售券商",
                "数字钱包",
            ],
        },
        "asset_managers": {
            "name": "资管 / 另类资产",
            "description": "资产管理、ETF、另类资产、私募市场和财富管理。",
            "core_symbols": [
                "BLK",
                "BX",
                "KKR",
                "APO",
                "ARES",
            ],
            "symbols": [
                "BLK",
                "BX",
                "KKR",
                "APO",
                "ARES",
                "TROW",
                "BEN",
                "AMP",
            ],
            "etfs": [
                "XLF",
                "KCE",
            ],
            "keywords_cn": [
                "资管",
                "另类资产",
                "私募市场",
                "ETF资金流",
                "财富管理",
            ],
            "keywords_en": [
                "asset manager",
                "alternative asset",
                "private markets",
                "ETF flows",
                "wealth management",
            ],
        },
    },

    "consumer_retail": {
        "consumer_staples": {
            "core_symbols": [
                "KO",
                "PEP",
                "PG",
                "WMT",
                "COST",
            ],
            "symbols": [
                "KO",
                "PEP",
                "PG",
                "WMT",
                "COST",
                "MDLZ",
                "CL",
                "KMB",
                "GIS",
                "XLP",
            ],
            "keywords_en": [
                "staples pricing",
                "defensive consumption",
                "grocery demand",
            ],
            "keywords_cn": [
                "必选消费提价",
                "防御消费",
                "商超需求",
            ],
        },
        "consumer_discretionary": {
            "core_symbols": [
                "AMZN",
                "HD",
                "LOW",
                "NKE",
                "MCD",
                "SBUX",
            ],
            "symbols": [
                "AMZN",
                "HD",
                "LOW",
                "NKE",
                "SBUX",
                "MCD",
                "TGT",
                "TJX",
                "LULU",
                "BKNG",
                "MAR",
                "XLY",
            ],
            "keywords_en": [
                "consumer spending",
                "retail sales",
                "same-store sales",
                "travel demand",
            ],
            "keywords_cn": [
                "消费者支出",
                "零售销售",
                "同店销售",
                "旅游需求",
            ],
        },
        "ecommerce_platforms": {
            "core_symbols": [
                "AMZN",
                "SHOP",
                "MELI",
                "PDD",
                "BABA",
            ],
            "symbols": [
                "AMZN",
                "SHOP",
                "MELI",
                "BABA",
                "PDD",
                "JD",
                "SE",
                "ETSY",
                "EBAY",
            ],
            "keywords_en": [
                "online GMV",
                "marketplace growth",
                "cross-border ecommerce",
            ],
            "keywords_cn": [
                "线上GMV",
                "平台增长",
                "跨境电商",
            ],
        },
    },

    "utilities_infrastructure": {
        "regulated_utilities": {
            "core_symbols": [
                "NEE",
                "DUK",
                "SO",
                "AEP",
                "EXC",
            ],
            "symbols": [
                "NEE",
                "DUK",
                "SO",
                "D",
                "AEP",
                "EXC",
                "SRE",
                "XLU",
                "VPU",
            ],
            "keywords_en": [
                "utility rate base",
                "electricity load growth",
                "regulated power",
            ],
            "keywords_cn": [
                "公用事业资产基数",
                "用电负荷增长",
                "受监管电力",
            ],
        },
        "nuclear_power": {
            "core_symbols": [
                "CEG",
                "VST",
                "GEV",
                "CCJ",
                "SMR",
            ],
            "symbols": [
                "CEG",
                "VST",
                "GEV",
                "CCJ",
                "SMR",
                "UEC",
                "URA",
                "URNM",
            ],
            "keywords_en": [
                "nuclear power demand",
                "AI datacenter power",
                "baseload electricity",
            ],
            "keywords_cn": [
                "核电需求",
                "AI数据中心电力",
                "基荷电力",
            ],
        },
        "grid_infrastructure": {
            "core_symbols": [
                "ETN",
                "PWR",
                "GEV",
                "HUBB",
                "EMR",
            ],
            "symbols": [
                "ETN",
                "PWR",
                "EMR",
                "HUBB",
                "GNRC",
                "GEV",
                "VRT",
                "GRID",
                "PAVE",
            ],
            "keywords_en": [
                "grid bottleneck",
                "transformer shortage",
                "electrification capex",
            ],
            "keywords_cn": [
                "电网瓶颈",
                "变压器短缺",
                "电气化资本开支",
            ],
        },
    },

    "software_cloud_internet": {
        "cloud_platforms": {
            "core_symbols": [
                "MSFT",
                "AMZN",
                "GOOGL",
                "ORCL",
            ],
            "symbols": [
                "MSFT",
                "AMZN",
                "GOOGL",
                "ORCL",
                "IBM",
                "NET",
                "SNOW",
                "DDOG",
                "SKYY",
            ],
            "keywords_en": [
                "cloud growth",
                "AI cloud",
                "hyperscaler capex",
            ],
            "keywords_cn": [
                "云增长",
                "AI云",
                "云厂商资本开支",
            ],
        },
        "saas_enterprise": {
            "core_symbols": [
                "CRM",
                "NOW",
                "ADBE",
                "SNOW",
                "DDOG",
            ],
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
                "MDB",
                "ZS",
                "NET",
            ],
            "keywords_en": [
                "enterprise software demand",
                "SaaS growth",
                "AI software",
            ],
            "keywords_cn": [
                "企业软件需求",
                "SaaS增长",
                "AI软件",
            ],
        },
        "cybersecurity": {
            "core_symbols": [
                "PANW",
                "CRWD",
                "ZS",
                "FTNT",
                "NET",
            ],
            "symbols": [
                "PANW",
                "CRWD",
                "ZS",
                "FTNT",
                "OKTA",
                "S",
                "NET",
                "CHKP",
                "CYBR",
                "CIBR",
                "HACK",
            ],
            "keywords_en": [
                "security spending",
                "cloud security",
                "AI security",
            ],
            "keywords_cn": [
                "安全支出",
                "云安全",
                "AI安全",
            ],
        },
        "internet_ads": {
            "core_symbols": [
                "GOOGL",
                "META",
                "AMZN",
                "TTD",
                "RDDT",
            ],
            "symbols": [
                "GOOGL",
                "META",
                "SNAP",
                "PINS",
                "RDDT",
                "TTD",
                "AMZN",
                "XLC",
                "FDN",
            ],
            "keywords_en": [
                "digital advertising",
                "AI ad tools",
                "social engagement",
            ],
            "keywords_cn": [
                "数字广告",
                "AI广告工具",
                "社交参与度",
            ],
        },
    },

    "dividend_defensive": {
        "dividend_quality": {
            "core_symbols": [
                "KO",
                "PEP",
                "PG",
                "JNJ",
                "MCD",
                "XOM",
                "CVX",
            ],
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
                "ABBV",
                "MO",
                "PM",
                "VIG",
                "SCHD",
                "DVY",
                "HDV",
            ],
            "keywords_en": [
                "dividend growth",
                "shareholder return",
                "defensive yield",
            ],
            "keywords_cn": [
                "股息增长",
                "股东回报",
                "防御收益",
            ],
        },
        "defensive_sectors": {
            "core_symbols": [
                "XLU",
                "XLP",
                "XLV",
                "SO",
                "DUK",
                "PG",
                "KO",
            ],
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
                "NEE",
                "JNJ",
                "USMV",
                "SPLV",
            ],
            "keywords_en": [
                "defensive rotation",
                "low volatility",
                "risk-off equity",
            ],
            "keywords_cn": [
                "防御轮动",
                "低波动",
                "避险权益",
            ],
        },
    },

    "crypto_digital_assets": {
        "bitcoin_crypto_beta": {
            "core_symbols": [
                "IBIT",
                "FBTC",
                "GBTC",
                "COIN",
                "MSTR",
            ],
            "symbols": [
                "BTC-USD",
                "IBIT",
                "FBTC",
                "GBTC",
                "COIN",
                "MSTR",
                "BITO",
                "ETHA",
                "ETHE",
            ],
            "keywords_en": [
                "bitcoin ETF flow",
                "crypto risk appetite",
                "digital asset treasury",
            ],
            "keywords_cn": [
                "比特币ETF资金流",
                "加密风险偏好",
                "数字资产财库",
            ],
        },
        "crypto_infrastructure": {
            "core_symbols": [
                "COIN",
                "MARA",
                "RIOT",
                "CLSK",
                "HOOD",
            ],
            "symbols": [
                "COIN",
                "MARA",
                "RIOT",
                "CLSK",
                "HOOD",
                "SQ",
                "HUT",
                "IREN",
                "WULF",
                "BITQ",
                "BLOK",
            ],
            "keywords_en": [
                "crypto exchange volume",
                "bitcoin mining",
                "stablecoin regulation",
            ],
            "keywords_cn": [
                "加密交易量",
                "比特币挖矿",
                "稳定币监管",
            ],
        },
    },
}


def _merge_unique_text_list(
    base_values: List[str],
    patch_values: List[str],
) -> List[str]:
    seen = set()
    output = []

    for value in list(base_values or []) + list(patch_values or []):
        clean_value = str(value or "").strip()

        if not clean_value:
            continue

        key = clean_value.upper()

        if key in seen:
            continue

        seen.add(key)
        output.append(clean_value)

    return output


def _ensure_subtheme(
    major_theme_id: str,
    subtheme_id: str,
    patch: Dict[str, Any],
) -> Dict[str, Any]:
    major_theme = THEME_UNIVERSE.setdefault(
        major_theme_id,
        {
            "name": major_theme_id,
            "display_name": major_theme_id,
            "description": "",
            "keywords_cn": [],
            "keywords_en": [],
            "subthemes": {},
        },
    )

    subthemes = major_theme.setdefault(
        "subthemes",
        {},
    )

    if subtheme_id not in subthemes:
        subthemes[subtheme_id] = {
            "name": patch.get("name", subtheme_id),
            "description": patch.get("description", ""),
            "symbols": [],
            "etfs": [],
            "keywords_cn": [],
            "keywords_en": [],
            "core_symbols": [],
        }

    return subthemes[subtheme_id]


def apply_representative_theme_patches() -> None:
    for major_theme_id, subtheme_patches in REPRESENTATIVE_THEME_PATCHES.items():
        for subtheme_id, patch in subtheme_patches.items():
            subtheme = _ensure_subtheme(
                major_theme_id=major_theme_id,
                subtheme_id=subtheme_id,
                patch=patch,
            )

            if patch.get("name") and not subtheme.get("name"):
                subtheme["name"] = patch["name"]

            if patch.get("description") and not subtheme.get("description"):
                subtheme["description"] = patch["description"]

            for key in [
                "symbols",
                "etfs",
                "keywords_cn",
                "keywords_en",
                "core_symbols",
            ]:
                subtheme[key] = _merge_unique_text_list(
                    list(subtheme.get(key, [])),
                    list(patch.get(key, [])),
                )

            for symbol in subtheme.get("core_symbols", []):
                if symbol not in subtheme.get("symbols", []):
                    subtheme["symbols"].append(symbol)


apply_representative_theme_patches()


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
                "core_symbols": list(subtheme.get("core_symbols", [])),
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
                    "core_symbols": list(subtheme.get("core_symbols", [])),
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
# 资讯事件分类增强层 v2
#
# 目的：
# 1. 提高 Alpaca News / 人工资讯 到行业主题的匹配率。
# 2. 降低热力图里大量“事件 0.0”的情况。
# 3. 保留原有 THEME_UNIVERSE 和原有 API，不删除任何已有主题。
# 4. 通过关键词、公司别名、股票代码、ETF 多通道匹配主题。
#
# 注意：
# - 这里只做研究模拟用的规则增强。
# - 不调用外部 AI。
# - 不构成真实交易建议。
# ============================================================

NEWS_CLASSIFICATION_VERSION = "news_classification_v2"

COMPANY_ALIAS_MAP: Dict[str, List[str]] = {
    "SPCX": [
        "spacex",
        "space x",
        "starlink",
        "falcon",
        "dragon spacecraft",
        "starship",
        "sequoia capital partner roelof botha",
    ],
    "RKLB": [
        "rocket lab",
        "electron rocket",
        "neutron rocket",
    ],
    "LUNR": [
        "intuitive machines",
        "lunar lander",
        "moon mission",
    ],
    "ASTS": [
        "ast spacemobile",
        "space-based cellular",
        "satellite broadband",
    ],
    "IRDM": [
        "iridium",
        "satellite communications",
    ],
    "PL": [
        "planet labs",
        "earth observation",
    ],
    "NVDA": [
        "nvidia",
        "blackwell",
        "cuda",
        "gb200",
        "h100",
        "h200",
        "gpu supplier",
    ],
    "AMD": [
        "advanced micro devices",
        "mi300",
        "mi350",
        "radeon",
        "epyc",
    ],
    "AVGO": [
        "broadcom",
        "custom silicon",
        "ai asic",
        "vmware",
    ],
    "MRVL": [
        "marvell",
        "optical dsp",
        "custom chip",
    ],
    "SMCI": [
        "super micro",
        "supermicro",
        "ai server",
    ],
    "MU": [
        "micron",
        "hbm",
        "dram",
        "nand",
    ],
    "TSM": [
        "taiwan semiconductor",
        "tsmc",
        "cowos",
    ],
    "ASML": [
        "asml",
        "euv",
        "lithography",
    ],
    "MSFT": [
        "microsoft",
        "azure",
        "copilot",
        "openai",
    ],
    "GOOGL": [
        "google",
        "alphabet",
        "gemini",
        "waymo",
    ],
    "META": [
        "meta",
        "facebook",
        "instagram",
        "llama",
    ],
    "AMZN": [
        "amazon",
        "aws",
        "anthropic",
    ],
    "PLTR": [
        "palantir",
        "aip",
    ],
    "VRT": [
        "vertiv",
        "liquid cooling",
        "datacenter power",
        "data center power",
    ],
    "ETN": [
        "eaton",
        "electrical equipment",
        "transformer",
    ],
    "PWR": [
        "quanta services",
        "grid construction",
    ],
    "CEG": [
        "constellation energy",
        "nuclear power",
        "ai power deal",
    ],
    "VST": [
        "vistra",
        "power producer",
    ],
    "GEV": [
        "ge vernova",
        "grid equipment",
        "gas turbine",
    ],
    "FCX": [
        "freeport",
        "freeport-mcmoran",
        "copper miner",
    ],
    "SCCO": [
        "southern copper",
    ],
    "TECK": [
        "teck resources",
    ],
    "NEM": [
        "newmont",
    ],
    "GOLD": [
        "barrick",
        "barrick gold",
    ],
    "GLD": [
        "gold etf",
        "spot gold",
    ],
    "SLV": [
        "silver etf",
        "spot silver",
    ],
    "CCJ": [
        "cameco",
    ],
    "URA": [
        "uranium etf",
    ],
    "XOM": [
        "exxon",
        "exxon mobil",
    ],
    "CVX": [
        "chevron",
    ],
    "LNG": [
        "cheniere",
        "lng export",
    ],
    "LLY": [
        "eli lilly",
        "zepbound",
        "mounjaro",
    ],
    "NVO": [
        "novo nordisk",
        "wegovy",
        "ozempic",
    ],
    "XBI": [
        "biotech etf",
    ],
    "IBIT": [
        "ishares bitcoin trust",
        "bitcoin etf",
    ],
    "FBTC": [
        "fidelity bitcoin",
    ],
    "COIN": [
        "coinbase",
        "crypto exchange",
    ],
    "MSTR": [
        "microstrategy",
        "bitcoin treasury",
    ],
    "HOOD": [
        "robinhood",
        "retail brokerage",
    ],
    "JPM": [
        "jpmorgan",
        "jp morgan",
    ],
    "BAC": [
        "bank of america",
    ],
    "GS": [
        "goldman sachs",
    ],
    "MS": [
        "morgan stanley",
    ],
    "BLK": [
        "blackrock",
    ],
    "BX": [
        "blackstone",
    ],
    "TSLA": [
        "tesla",
        "robotaxi",
        "optimus",
    ],
}

NEWS_THEME_KEYWORD_PATCHES: Dict[str, Dict[str, List[str]]] = {
    "ai_technology": {
        "keywords_en": [
            "openai",
            "anthropic",
            "generative ai",
            "ai boom",
            "ai infrastructure",
            "ai capex",
            "ai datacenter",
            "ai data center",
            "ai model",
            "frontier model",
            "agentic ai",
            "ai agent",
            "gpu cluster",
        ],
        "keywords_cn": [
            "生成式AI",
            "AI基础设施",
            "AI资本开支",
            "AI数据中心",
            "智能体",
            "大模型训练",
            "大模型推理",
        ],
    },
    "semiconductors_electronics": {
        "keywords_en": [
            "hbm",
            "dram",
            "nand",
            "cowos",
            "euv",
            "ai asic",
            "custom silicon",
            "chip supply",
            "semiconductor cycle",
        ],
        "keywords_cn": [
            "HBM",
            "DRAM",
            "NAND",
            "CoWoS",
            "EUV",
            "AI ASIC",
            "定制硅",
            "芯片周期",
        ],
    },
    "aerospace_defense": {
        "keywords_en": [
            "spacex",
            "starlink",
            "falcon",
            "starship",
            "space etf",
            "space economy",
            "rocket launch",
            "satellite constellation",
            "defense spending",
            "missile defense",
            "drone warfare",
        ],
        "keywords_cn": [
            "SpaceX",
            "星链",
            "猎鹰火箭",
            "星舰",
            "航天ETF",
            "太空经济",
            "火箭发射",
            "卫星星座",
            "国防开支",
            "导弹防御",
            "无人机作战",
        ],
    },
    "crypto_digital_assets": {
        "keywords_en": [
            "bitcoin etf",
            "bitcoin treasury",
            "stablecoin bill",
            "crypto regulation",
            "ethereum etf",
            "digital asset treasury",
            "crypto exchange volume",
        ],
        "keywords_cn": [
            "比特币ETF",
            "比特币财库",
            "稳定币法案",
            "加密监管",
            "以太坊ETF",
            "数字资产财库",
            "加密交易量",
        ],
    },
    "resources_metals": {
        "keywords_en": [
            "copper deficit",
            "gold safe haven",
            "central bank gold buying",
            "uranium rally",
            "critical minerals",
            "rare earth export",
            "lithium price",
            "silver squeeze",
            "mine disruption",
        ],
        "keywords_cn": [
            "铜供需缺口",
            "黄金避险",
            "央行购金",
            "铀价上涨",
            "关键矿产",
            "稀土出口",
            "锂价",
            "白银逼空",
            "矿山扰动",
        ],
    },
    "energy_chemicals": {
        "keywords_en": [
            "brent crude",
            "wti crude",
            "oil inventory",
            "opec",
            "lng export",
            "natural gas demand",
            "gas-fired power",
            "chemical margin",
        ],
        "keywords_cn": [
            "布伦特原油",
            "WTI原油",
            "原油库存",
            "欧佩克",
            "LNG出口",
            "天然气需求",
            "燃气发电",
            "化工价差",
        ],
    },
    "healthcare_biotech": {
        "keywords_en": [
            "fda approval",
            "phase 2",
            "phase 3",
            "clinical readout",
            "glp-1",
            "obesity drug",
            "oncology data",
            "adc deal",
            "biotech funding",
        ],
        "keywords_cn": [
            "FDA获批",
            "二期临床",
            "三期临床",
            "临床读出",
            "GLP-1",
            "减重药",
            "肿瘤数据",
            "ADC交易",
            "生物科技融资",
        ],
    },
    "financials_fintech": {
        "keywords_en": [
            "net interest income",
            "credit loss",
            "investment banking revenue",
            "ipo pipeline",
            "trading volume",
            "asset management inflow",
            "payment volume",
        ],
        "keywords_cn": [
            "净利息收入",
            "信用损失",
            "投行业务收入",
            "IPO储备",
            "交易量",
            "资管流入",
            "支付交易额",
        ],
    },
    "utilities_infrastructure": {
        "keywords_en": [
            "electricity load growth",
            "grid bottleneck",
            "transformer shortage",
            "nuclear restart",
            "baseload power",
            "datacenter power demand",
        ],
        "keywords_cn": [
            "用电负荷增长",
            "电网瓶颈",
            "变压器短缺",
            "核电重启",
            "基荷电力",
            "数据中心电力需求",
        ],
    },
    "software_cloud_internet": {
        "keywords_en": [
            "cloud growth",
            "enterprise ai",
            "saas demand",
            "cybersecurity spending",
            "digital advertising recovery",
            "ai monetization",
        ],
        "keywords_cn": [
            "云增长",
            "企业AI",
            "SaaS需求",
            "网络安全支出",
            "数字广告恢复",
            "AI商业化",
        ],
    },
    "consumer_retail": {
        "keywords_en": [
            "retail sales",
            "consumer spending",
            "same-store sales",
            "e-commerce growth",
            "travel demand",
            "restaurant traffic",
        ],
        "keywords_cn": [
            "零售销售",
            "消费者支出",
            "同店销售",
            "电商增长",
            "旅游需求",
            "餐饮客流",
        ],
    },
    "dividend_defensive": {
        "keywords_en": [
            "defensive rotation",
            "dividend growth",
            "shareholder return",
            "risk-off",
            "low volatility",
        ],
        "keywords_cn": [
            "防御轮动",
            "股息增长",
            "股东回报",
            "避险",
            "低波动",
        ],
    },
}


def _append_theme_keywords_v2() -> None:
    for major_theme_id, patch in NEWS_THEME_KEYWORD_PATCHES.items():
        theme = THEME_UNIVERSE.get(major_theme_id)

        if not theme:
            continue

        theme["keywords_cn"] = _merge_unique_text_list(
            list(theme.get("keywords_cn", [])),
            list(patch.get("keywords_cn", [])),
        )

        theme["keywords_en"] = _merge_unique_text_list(
            list(theme.get("keywords_en", [])),
            list(patch.get("keywords_en", [])),
        )


def _text_contains_phrase_v2(
    normalized_text: str,
    phrase: str,
) -> bool:
    clean_phrase = normalize_text(phrase)

    if not clean_phrase:
        return False

    return clean_phrase in normalized_text


def _matched_keywords_v2(
    normalized_text: str,
    keywords: List[str],
) -> List[str]:
    output = []

    for keyword in keywords or []:
        clean_keyword = str(keyword or "").strip()

        if not clean_keyword:
            continue

        if _text_contains_phrase_v2(normalized_text, clean_keyword):
            output.append(clean_keyword)

    return output


def _extract_symbols_and_aliases_v2(text: str) -> Dict[str, Any]:
    normalized = normalize_text(text)
    known_symbols = set(get_all_symbols() + get_all_etfs())
    matched_symbols = []
    matched_aliases = []

    padded_text = (
        " "
        + re.sub(r"[^a-zA-Z0-9\-\._]+", " ", str(text or "").upper())
        + " "
    )

    for symbol in sorted(known_symbols, key=len, reverse=True):
        if not symbol:
            continue

        if f" {symbol.upper()} " in padded_text:
            matched_symbols.append(symbol.upper())

    for symbol, aliases in COMPANY_ALIAS_MAP.items():
        for alias in aliases:
            if _text_contains_phrase_v2(normalized, alias):
                matched_symbols.append(symbol.upper())
                matched_aliases.append(
                    {
                        "symbol": symbol.upper(),
                        "alias": alias,
                    }
                )

    return {
        "symbols": unique_list(matched_symbols),
        "aliases": matched_aliases,
    }


def _subtheme_symbol_match_score_v2(
    matched_symbols: List[str],
    subtheme: Dict[str, Any],
) -> Dict[str, Any]:
    subtheme_symbols = set(unique_list(list(subtheme.get("symbols", []))))
    subtheme_etfs = set(unique_list(list(subtheme.get("etfs", []))))
    subtheme_core = set(unique_list(list(subtheme.get("core_symbols", []))))

    matched = []

    for symbol in matched_symbols:
        if symbol in subtheme_symbols or symbol in subtheme_etfs:
            matched.append(symbol)

    score = 0

    for symbol in matched:
        if symbol in subtheme_core:
            score += 8
        elif symbol in subtheme_symbols:
            score += 5
        elif symbol in subtheme_etfs:
            score += 4

    return {
        "score": score,
        "matched_symbols": unique_list(matched),
    }


def classify_event_text(text: str, max_results: int = 5) -> List[Dict[str, Any]]:
    """
    v2 规则分类：
    1. 大方向关键词匹配
    2. 细分板块关键词匹配
    3. 股票代码 / ETF 直接匹配
    4. 公司别名匹配，例如 SpaceX / Starlink / Nvidia / Broadcom
    5. 保留可解释字段，方便复盘为什么新闻归到某个主题
    """
    normalized = normalize_text(text)
    direction_info = estimate_event_direction_score(text)
    symbol_info = _extract_symbols_and_aliases_v2(text)
    matched_symbols_global = symbol_info["symbols"]
    matched_aliases_global = symbol_info["aliases"]

    candidates = []

    for major_theme_id, theme in THEME_UNIVERSE.items():
        matched_major_keywords = (
            _matched_keywords_v2(normalized, list(theme.get("keywords_cn", [])))
            + _matched_keywords_v2(normalized, list(theme.get("keywords_en", [])))
        )

        major_keyword_score = len(matched_major_keywords)

        for subtheme_id, subtheme in theme.get("subthemes", {}).items():
            matched_subtheme_keywords = (
                _matched_keywords_v2(normalized, list(subtheme.get("keywords_cn", [])))
                + _matched_keywords_v2(normalized, list(subtheme.get("keywords_en", [])))
            )

            symbol_match = _subtheme_symbol_match_score_v2(
                matched_symbols=matched_symbols_global,
                subtheme=subtheme,
            )

            keyword_score = (
                major_keyword_score
                + len(matched_subtheme_keywords) * 2
            )

            total_match_score = (
                keyword_score
                + symbol_match["score"]
            )

            if total_match_score <= 0:
                continue

            direction_adjustment = direction_info["raw_direction_score"]
            estimated_event_score = (
                total_match_score * 2
                + direction_adjustment
            )

            matched_symbols = symbol_match["matched_symbols"]

            alias_matches = [
                item
                for item in matched_aliases_global
                if item.get("symbol") in matched_symbols
            ]

            candidates.append(
                {
                    "major_theme_id": major_theme_id,
                    "major_theme_name": theme.get("name"),
                    "major_display_name": theme.get("display_name", theme.get("name")),
                    "subtheme_id": subtheme_id,
                    "subtheme_name": subtheme.get("name"),
                    "matched_keyword_score": total_match_score,
                    "keyword_score": keyword_score,
                    "symbol_match_score": symbol_match["score"],
                    "estimated_direction": direction_info["direction"],
                    "estimated_event_score": estimated_event_score,
                    "affected_symbols": list(subtheme.get("symbols", [])),
                    "affected_etfs": list(subtheme.get("etfs", [])),
                    "matched_symbols": matched_symbols,
                    "matched_aliases": alias_matches,
                    "matched_major_keywords": matched_major_keywords[:20],
                    "matched_subtheme_keywords": matched_subtheme_keywords[:20],
                    "classification_method": NEWS_CLASSIFICATION_VERSION,
                }
            )

    candidates.sort(
        key=lambda item: (
            item["matched_keyword_score"],
            item["symbol_match_score"],
            abs(item["estimated_event_score"]),
        ),
        reverse=True,
    )

    return candidates[:max(1, max_results)]


_append_theme_keywords_v2()


# ============================================================
# 资讯事件分类增强层 v2 结束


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
