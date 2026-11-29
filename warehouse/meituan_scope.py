"""Conservative occupational scope; AI tool use does not establish a software role."""
import re
from collectors.enterprise import OVERSEAS

VERSION='meituan-occupation-1.0'
NONTECH=re.compile(r'产品经理|产品专家|产品负责人|策略产品|AI产品|软件产品|数据产品|组织|人力|招聘|培训|教研|文化|设计师|财务|会计|审计|合规|公共事务|政府事务|廉正|法务|电销|销售|采购|商务|酒店开发|招商|选址|绩效|理赔|设备运维|车辆运维|运维前线|区域安全|安全经理|食品安全|工艺|SQE|机械|车身|电池.*结构|电气部件|可靠性设计|硬件系统|嵌入式硬件|硬件研发|硬件产品|射频|天线|项目管理|算法运营|平台运营|开发者生态')
SOFTWARE_ROLE=re.compile(r'算法工程师|(?:软件|前端|后端|后台|全栈|客户端|服务端|智能化)(?:研发|开发)?工程师|(?:软件|平台|系统)架构师')
TECH_TITLE=re.compile(r'软件|前端|后端|后台|全栈|客户端|服务端|算法|大数据|数据分析|数据科学|数据开发|数据工程|数仓|数据仓库|数据库|数据平台|机器学习|深度学习|计算机视觉|自然语言|大模型.*(?:研发|开发|工程师|算法)|(?:AI|Agent).*(?:研发|开发|工程师|架构师)|测试开发|开发测试|自动化测试|软件测试|SRE|DevOps|网络安全|信息安全|安全研究|安全工程师|渗透',re.I)


def decide(job):
    title=job['title_raw'];cat=job.get('category_raw');places=job.get('locations_raw') or []
    if places and all(OVERSEAS.search(p) for p in places):return False,'工作地点均为境外或港澳台'
    if SOFTWARE_ROLE.search(title):return True,'明确的软件/算法研发职业优先于财务/销售等业务部门或系统名称'
    if NONTECH.search(title):return False,'职业职责属于非核心业务/实体硬件/设计；AI工具使用不改变职业范围'
    if TECH_TITLE.search(title):return True,'标题明确软件、数据、算法或软件安全测试职责'
    if cat in ('软件','算法'):
        return True,'官网明确软件/算法职业类别且无非技术职业冲突'
    if cat=='运维' and re.search(r'安全|运维|基础设施|系统|网络',title):
        return True,'官网技术运维类别与标题共同支持系统或信息安全职责'
    if cat=='测试' and re.search(r'测试',title) and not re.search(r'HIL|可靠性|电气|工艺|硬件',title):
        return True,'官网测试类别且不属于实体硬件试验'
    return False,'职业证据不足；不以正文AI工具或宽泛开发/安全字样纳入核心'
