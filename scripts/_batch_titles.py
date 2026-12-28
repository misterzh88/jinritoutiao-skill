import importlib, re, sys, itertools
ctr=importlib.import_module("ctr_gate"); tr=importlib.import_module("title_readability"); hg=importlib.import_module("hook_gate")

def angle_of(t): return ctr.detect_angle(t)

def diag(t):
    n=len(re.sub(r"\s","",t))
    defs=ctr.check_defects(t)
    hard=[x for x in defs if "（软）" not in x]
    ang=angle_of(t)
    r=hg.evaluate(t)
    warns,_=tr.scan(t)
    return n,defs,hard,ang,r,warns

# 每篇 5 条，角度互异：好奇缺口 / 反差 / 利害 / 画面动作 / 负空间
# 达标 3 条靠「？+你」「你+偏偏」「万万+你」凑 2 条 hook 闸
POOL={
"A30":[
 "她掏7.3万刷了对面9栋，业委会的奖她为什么没接，你服气吗",
 "基金停了没人批，她却掏7.3万刷了9栋外墙，你服气吗",
 "她掏7.3万刷了对面9栋拒署名，偏偏基金没人批，你家门脸谁管",
 "她在小区扛着刷子把9栋整面外墙刷了，前后花掉7.3万",
 "她扛着刷子在小区把9栋整面外墙都刷了，基金停掉大半年没人批",
],
"A24":[
 "你点的25元水鸟，老板拍着冰柜说冻的是豹猫，你敢信吗？",
 "老板拍着后厨冰柜说检查会打招呼，豹猫却卖158元你敢点吗",
 "你点的200元小鸟，老板揭开冰柜是豹猫，这野味你吃得心安吗",
 "土菜馆老板拍着网说检查偶尔来，519张细网还挂着没人管",
 "民警立案了14起，土菜馆老板拍着冰柜卖158元的豹猫被端了",
],
"B12":[
 "他失联快半年，母亲蹲在门口等消息，你到底想知道他去哪吗",
 "发小抱孩子劝不回，他偏偏递了护照飞泰国，你身边有这样的吗",
 "他拖着行李飞泰国被一笔十万勾走，发小万万没拦住，你拦得住吗",
 "监控拍下他出境那幕，发小追到机场硬拦，他头也不回地走了",
 "小姨说有人借他护照办了证，他偏递了护照，出境那天没人拦",
],
"B7":[
 "打工人刷卡坐地铁，起乘偏从6缩到4公里，你算过到底亏多少吗",
 "乘客刷卡坐地铁，起乘从6缩到4公里，你每天多掏几块算过吗",
 "打工人刷卡21年没人动价，这回却把起乘缩到4公里，你认吗",
 "打工人刷卡坐地铁，监控当场拍下闸机跳价，每月多掏0.9元",
 "打工人刷卡坐地铁，起乘没人动过价，这回缩到4公里多掏0.9元",
],
}

MODE=sys.argv[1] if len(sys.argv)>1 else "diag"

if MODE=="diag":
    for name,cands in POOL.items():
        print("="*20,name,"="*20)
        for i,t in enumerate(cands,1):
            n,defs,hard,ang,r,warns=diag(t)
            tag="✓" if (n>=26 and n<=30 and not hard and r["pass_cnt"]>=2 and not warns) else "✗"
            g=r["gates"]
            gline=" ".join(f"{k[1]}{'✓' if v else '×'}" for k,v in g.items())
            print(f"  {tag}[{i}|{n}字|{ang}|{gline}|谜底{r['revealed']}] {t}")
            for h in hard: print("       硬:",h)
            if n<26 or n>30: print(f"       长度:{n} {'偏短' if n<26 else '超长'}")
            for w in warns: print("       可读WARN:",w)
            for f in r["fails"]: print("       hook:",f)

if MODE=="batch":
    keys = sys.argv[2:] if len(sys.argv)>2 else list(POOL.keys())
    for name in keys:
        cands=POOL[name]
        print("\n"+"#"*66)
        print(f"# {name}（{len(cands)} 条候选）")
        print("#"*66)
        # 逐条字数与缺陷概览
        for i,t in enumerate(cands,1):
            n,defs,hard,ang,r,warns=diag(t)
            st=ctr.check_length(t)
            mark="软" if (defs and not hard) else ("硬" if hard else "净")
            print(f"  {i}. {n}字[{ang}][{st[1]}][缺陷{mark}] {t}")
        # 三闸批量
        c_ok,c_lines=ctr.score_batch(cands)
        t_ok,t_lines=tr.scan_batch(cands)
        h_ok,h_lines=hg.evaluate_batch(cands)
        for tag,ok,lines in [("CTR批量",c_ok,c_lines),("可读批量",t_ok,t_lines),("HOOK批量",h_ok,h_lines)]:
            print(f"\n----- {tag} = {'PASS' if ok else 'RED'} -----")
            print("\n".join(lines))
        verdict = "PASS" if (c_ok and t_ok and h_ok) else "RED"
        print(f"\n>>> {name} 三闸批量综合 = {verdict}")

if MODE=="verify":
    for name,cands in POOL.items():
        # 锁定该篇 hook 单条 pass_cnt 最高且无硬缺陷无谜底那条
        best=None
        for t in cands:
            n,defs,hard,ang,r,warns=diag(t)
            score=r["pass_cnt"]*10 - (2 if hard else 0) - (1 if r["revealed"] else 0) - len(warns) - (1 if not (n>=26 and n<=30) else 0)
            if best is None or score>best[0]: best=(score,t,n,hard,ang,r,warns)
        s,t,n,hard,ang,r,warns=best
        clean=(n>=26 and n<=30 and not hard and r["pass_cnt"]>=2 and not warns and not r["revealed"])
        print(f"{name} 建议锁定: {'LOCKED-OK' if clean else 'REVIEW'} | {n}字 | [{ang}] | {t}")
        if hard: print("   硬:",hard)
        g=r["gates"]; print("   hook:", " ".join(f"{k[1]}{'✓' if v else '×'}" for k,v in g.items()), f"pass={r['pass_cnt']}")
        for w in warns: print("   可读WARN:",w)
