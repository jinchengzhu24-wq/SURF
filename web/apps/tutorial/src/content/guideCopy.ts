export type Lang = "zh" | "en";
export type FlowFilter = "all" | "required" | "optional";
export type FlowRequirement = "required" | "optional";

export const DEMO_STAGE1_ROWS: readonly string[] = [
  "############",
  "#....#.....#",
  "#.p.s#...t.#",
  "#....@.@@..#",
  "#..s.......#",
  "#......#...#",
  "#....t.#...#",
  "#..@@......#",
  "#..........#",
  "############",
];

export const DEMO_STAGE2_ROWS: readonly string[] = [
  "############",
  "#....#.....#",
  "#.p.s....t.#",
  "#....@.@@..#",
  "#..s.......#",
  "#......#...#",
  "#....t.#...#",
  "#..@@......#",
  "#..........#",
  "############",
];

export const DEMO_PROPOSAL_A_ROWS: readonly string[] = [
  "############",
  "#....#.....#",
  "#.p.s....t.#",
  "#...@@.@@..#",
  "#..s.......#",
  "#....###...#",
  "#....t.#...#",
  "#..@@......#",
  "#..........#",
  "############",
];

export const DEMO_PROPOSAL_B_ROWS: readonly string[] = [
  "############",
  "#....#.....#",
  "#.p.s....t.#",
  "#....@.@@..#",
  "#..s.......#",
  "#..........#",
  "#....t.....#",
  "#..@@......#",
  "#..........#",
  "############",
];

export const ROUTE_SHORTCUT_COORDS = [
  { x: 4, y: 2 },
  { x: 5, y: 2 },
  { x: 6, y: 2 },
  { x: 7, y: 2 },
  { x: 8, y: 2 },
  { x: 9, y: 2 },
] as const;

export const ROUTE_SOUTH_COORDS = [
  { x: 3, y: 4 },
  { x: 4, y: 4 },
  { x: 5, y: 4 },
  { x: 5, y: 5 },
  { x: 5, y: 6 },
] as const;

export const PROPOSAL_A_DIFF_COORDS = [
  { x: 4, y: 3 },
  { x: 5, y: 5 },
  { x: 6, y: 5 },
] as const;

export const PROPOSAL_B_DIFF_COORDS = [
  { x: 7, y: 5 },
  { x: 7, y: 6 },
] as const;

export interface RoadmapStep {
  id: string;
  anchor: string;
  stepNum: string;
  requirement: FlowRequirement;
  title: Record<Lang, string>;
  blurb: Record<Lang, string>;
  optionalTip?: Record<Lang, string>;
}

export const ROADMAP_STEPS: readonly RoadmapStep[] = [
  {
    id: "menu",
    anchor: "sec-prematch",
    stepNum: "01",
    requirement: "required",
    title: { zh: "主菜单点 Join game", en: "Hit Join game" },
    blurb: {
      zh: "正式双人冒险从这里发车；想先自己热热身？旁边的 Try it 随时免费试玩。",
      en: "Start the 2-player adventure here. Want a warm-up first? Try it is right below.",
    },
    optionalTip: {
      zh: "可选：点 Try it 先单人练手",
      en: "Optional: Try it solo first",
    },
  },
  {
    id: "checkin",
    anchor: "sec-prematch",
    stepNum: "02",
    requirement: "required",
    title: { zh: "填 6 题开局小档案", en: "6-Item Quick Check-in" },
    blurb: {
      zh: "新标签页会打开简短档案卡，填上昵称代号和几个小问题，提交后回游戏点 CONTINUE。",
      en: "A quick card opens in a new tab. Fill in your tag & 5 short picks, then click CONTINUE.",
    },
  },
  {
    id: "lobby",
    anchor: "sec-prematch",
    stepNum: "03",
    requirement: "required",
    title: { zh: "建房 / 输 6 位码并准备", en: "Room Code & Ready Up" },
    blurb: {
      zh: "一人点 CREATE ROOM 领 6 位房间码，另一人输入后点 JOIN ROOM；两人一起点 I'M READY!。",
      en: "One creates a 6-char code, the other joins. Both click I'M READY! to kick off.",
    },
  },
  {
    id: "dg",
    anchor: "sec-draft",
    stepNum: "04",
    requirement: "required",
    title: { zh: "4 道快问定初版方向", en: "4 Quick Style Picks" },
    blurb: {
      zh: "选出你希望对手体验的关卡手感，AI 会给一版难度与布局建议，点 LET'S BUILD! 生成初版。",
      en: "Answer 4 quick feel prompts, check AI's difficulty/layout suggestion, then hit LET'S BUILD!.",
    },
    optionalTip: {
      zh: "可选：全选 Any is fine! 或手动改参数",
      en: "Optional: Pick Any is fine! or tweak sliders",
    },
  },
  {
    id: "entry",
    anchor: "sec-draft",
    stepNum: "05",
    requirement: "required",
    title: { zh: "选语言，点「开始共创」", en: "Pick Language & Start" },
    blurb: {
      zh: "工作台直接嵌在游戏页里！选好中/英文（开局后锁定）再点「开始共创」，20 分钟倒计时才启动。",
      en: "The Lab opens right inside the page! Lock your language and hit Start — only now does the 20m timer start.",
    },
    optionalTip: {
      zh: "可选：开始前无限次「换一张地图」",
      en: "Optional: Regenerate map freely before starting",
    },
  },
  {
    id: "cocreate",
    anchor: "sec-workbench",
    stepNum: "06",
    requirement: "required",
    title: { zh: "20 分钟内定稿并留言", en: "Refine, Finalize & Leave a Note" },
    blurb: {
      zh: "在 20 分钟内打磨好你的关卡，点「就选这一版」锁定终稿，并给对面玩家留一句话。",
      en: "Polish your level within 20 min, click Finalize Stage, and write a short note for your partner.",
    },
    optionalTip: {
      zh: "可选：聊天 / AI 方案 / 画笔改图 / 下场试玩",
      en: "Optional: Chat / AI Plan / Brush Edit / Playtest",
    },
  },
  {
    id: "wait",
    anchor: "sec-showdown",
    stepNum: "07",
    requirement: "required",
    title: { zh: "等队友交卷，准备互换", en: "Wait for Partner's Level" },
    blurb: {
      zh: "谁先做完谁就先在候场区歇口气，双方都交卷后，PLAY PARTNER'S LEVEL 按钮立刻亮起！",
      en: "Finished early? Chill in the waiting room until both levels are locked in, then swap!",
    },
  },
  {
    id: "frog",
    anchor: "sec-showdown",
    stepNum: "08",
    requirement: "required",
    title: { zh: "化身青蛙：30 秒极限闯关", en: "Frog Mode: 30s Showdown" },
    blurb: {
      zh: "接管青蛙角色，用方向键 ↑↓←→ 在 30 秒内推箱子通关（R 重开）！动第一步才开始计时。",
      en: "Control the Frog with Arrow keys (+ R restart). Beat your partner's level in 30s once you have control!",
    },
  },
  {
    id: "wrapup",
    anchor: "sec-showdown",
    stepNum: "09",
    requirement: "required",
    title: { zh: "看战绩留言 + 赛后小反馈", en: "Results & Quick Wrap-up" },
    blurb: {
      zh: "双方通关用时、步数和悄悄话同屏揭晓！最后填完简短的赛后小反馈，大功告成！",
      en: "Compare times, moves, and notes side-by-side, finish the quick wrap-up card, and you're done!",
    },
  },
];

export interface MenuButtonInfo {
  id: "join" | "howto" | "try";
  label: string;
  requirement: FlowRequirement;
  badge: Record<Lang, string>;
  title: Record<Lang, string>;
  body: Record<Lang, string>;
  accent: "orange" | "green" | "blue";
}

export const MENU_BUTTONS: readonly MenuButtonInfo[] = [
  {
    id: "join",
    label: "Join game",
    requirement: "required",
    badge: { zh: "必经主线", en: "Required" },
    title: {
      zh: "Join game：开启双人互坑（共创）之旅！",
      en: "Join game: Launch the 2-player showdown!",
    },
    body: {
      zh: "点它正式进入联机大冒险：填开局小档案 → 进房间会合 → 一起跟 AI 造关卡 → 互换 30 秒限时挑战。",
      en: "Your main quest entry: quick check-in -> room lobby -> build a level with AI -> 30s swap showdown.",
    },
    accent: "orange",
  },
  {
    id: "howto",
    label: "How to play",
    requirement: "optional",
    badge: { zh: "随看随查", en: "Guide" },
    title: {
      zh: "How to play：也就是你正在看的这本冒险手册！",
      en: "How to play: You're reading it right now!",
    },
    body: {
      zh: "遇到规则拿不准、忘了青蛙用啥键、或者好奇哪些步骤可以跳过？随时回来翻两眼就行。",
      en: "Forgot which animal uses Arrow keys or which steps are optional? Pop back here anytime.",
    },
    accent: "green",
  },
  {
    id: "try",
    label: "Try it",
    requirement: "optional",
    badge: { zh: "可选热身", en: "Optional" },
    title: {
      zh: "Try it：单人推箱子热身房（不限时、不算成绩）",
      en: "Try it: Untimed solo warm-up!",
    },
    body: {
      zh: "手痒想先推两把箱子找找手感？进这里用狐狸角色（WASD）直接开推，随时退回主菜单。",
      en: "Want to warm up your thumbs? Hop in as the Fox (WASD) for a casual practice run anytime.",
    },
    accent: "blue",
  },
];

export interface DGQuestionSim {
  prompt: string;
  options: readonly { label: string; tag: string; isNoPref?: boolean }[];
}

export const DG_SIM_QUESTIONS: readonly DGQuestionSim[] = [
  {
    prompt: "How should players start?",
    options: [
      { label: "Let's go! Start right away.", tag: "fast" },
      { label: "Take a look at the boxes, goals, and paths.", tag: "balanced" },
      { label: "Look at the whole map and make a plan.", tag: "think" },
      { label: "Any is fine!", tag: "any", isNoPref: true },
    ],
  },
  {
    prompt: "How should box pushes work together?",
    options: [
      { label: "Most pushes work on their own.", tag: "fast" },
      { label: "Some pushes need the right place or order.", tag: "balanced" },
      { label: "Many pushes need other pushes first.", tag: "think" },
      { label: "Any is fine!", tag: "any", isNoPref: true },
    ],
  },
  {
    prompt: "Where should the important spots be?",
    options: [
      { label: "Keep them close together!", tag: "compact" },
      { label: "Put them in a few areas with paths between.", tag: "balanced" },
      { label: "Spread them all over the map!", tag: "open" },
      { label: "Any is fine!", tag: "any", isNoPref: true },
    ],
  },
  {
    prompt: "What kind of paths would you like?",
    options: [
      { label: "Short paths between close places!", tag: "compact" },
      { label: "Mostly direct paths, with a few side trips.", tag: "balanced" },
      { label: "Long paths to explore and come back!", tag: "open" },
      { label: "Any is fine!", tag: "any", isNoPref: true },
    ],
  },
];

export const DG_DIFFICULTIES = ["Easy", "Medium", "Hard", "Random"] as const;
export const DG_LAYOUTS = ["Compact", "Balanced", "Open", "Random"] as const;

export const UI_COPY = {
  zh: {
    eyebrow: "SOKOBAN AI DEMO · 玩家冒险手册",
    title: "推箱子共创大冒险：新人上手指南",
    subtitle: "用 AI 当建筑搭子，给对面造一道好玩的推箱子谜题，再限时 30 秒拆掉 TA 的关卡！",
    backToGame: "回到游戏",
    openSandbox: "无倒计时自由练手",
    langZh: "中文",
    langEn: "English",
    filterLabel: "筛选查看：",
    filterAll: "全部内容",
    filterRequired: "只看必经流程",
    filterOptional: "只看可选技巧",
    badgeRequired: "必经",
    badgeOptional: "可选",
    navItems: [
      { id: "sec-cast", label: "01 角色与键位" },
      { id: "sec-roadmap", label: "02 全程路线" },
      { id: "sec-prematch", label: "03 主菜单与房间" },
      { id: "sec-draft", label: "04 初版方向与准备" },
      { id: "sec-workbench", label: "05 共创工作台" },
      { id: "sec-showdown", label: "06 30秒互换战" },
      { id: "sec-cheatsheet", label: "07 必经/可选速查" },
    ],
    castSection: {
      title: "先认领你的两位像素小搭档（和它们的专属键盘）",
      desc: "别按错键啦！试玩自己关卡的是小狐狸，迎战对手关卡的是小青蛙——两位的键位不一样哦。",
      foxName: "小狐狸 · 自己的试玩员",
      foxRole: "试玩自己设计的关卡 & Try it 单人热身",
      foxKeysHint: "W / A / S / D 移动 · R 键原地重开",
      foxJoke: "狐狸负责在自己家门口踩点：确保自己造的谜题好玩又不至于把对手卡死在门口。",
      frogName: "小青蛙 · 30秒拆弹专家",
      frogRole: "正式挑战对手为你设计的关卡",
      frogKeysHint: "方向键 ↑ ↓ ← → 移动 · R 键极速重开",
      frogJoke: "轮到对面出题时，你就会变成这只小青蛙——手指请提前放在方向键上，倒计时一响就冲！",
      tilesTitle: "地图上的 5 种核心方块",
      tiles: [
        { kind: "box" as const, name: "箱子 (B1 / B2)", rule: "用力往前推，不能拉回来，也别推死角里！" },
        { kind: "target" as const, name: "目标点 (T1 / T2)", rule: "所有箱子都停在目标点上就算通关！" },
        { kind: "water" as const, name: "水域 (~)", rule: "过不去的天然屏障，人跟箱子都不能下水。" },
        { kind: "wall" as const, name: "石墙 (#)", rule: "既挡路又封边，最外圈必须严严实实用墙围住。" },
        { kind: "grass" as const, name: "可行走地面 (.)", rule: "安心落脚的地板，通往目标点的通道全靠它。" },
      ],
      timersTitle: "两个倒计时，别紧张！先看清什么时候才走表",
      timer20Title: "共创工作台 · 20 分钟",
      timer20Badge: "点「开始共创」才走表",
      timer20Body: "在入场预览界面端详地图、或者反复点「换一张地图」都不计入时间！只有选完语言、正式点下「开始共创」那一刻才开始 20 分钟倒数。",
      timer30Title: "挑战对手关卡 · 30 秒",
      timer30Badge: "能操控青蛙才走表",
      timer30Body: "进入对手关卡后，等画面加载就绪、真正把控制权交给你才开始 30 秒倒数。手滑推歪了别犹豫，立刻按 R 重开！",
    },
    roadmapSection: {
      title: "一图看懂：从进门到收工的 9 步路线",
      desc: "金色标「必经」的是主线必走关卡，青色标「可选」的是加分小彩蛋。点击任意一步可以直接跳过去看详情！",
    },
    prematchSection: {
      title: "开局三件事：主菜单、小档案、6 位房间码",
      desc: "记住：现在主菜单只有 3 个按钮（没有老版本里的 Server 按钮啦），点「Join game」就能直接开整！",
      menuCardTitle: "互动主菜单演示（点点看每个按钮干嘛用）",
      menuDisclaimer: "底部提示：系统会记录关卡游玩结果，但不会采集个人隐私信息。",
      checkinTitle: "进大厅前的两步必经手续",
      checkinSteps: [
        {
          req: "required" as const,
          title: "1. 开局小档案（6 道快问）",
          body: "点 Join game 后，先到新标签页填一个简短小档案（填上你的昵称代号和 5 个小问题）。提交完切回游戏页点 CONTINUE，就能进大厅了！",
        },
        {
          req: "required" as const,
          title: "2. 创建 / 加入房间 + 双人准备",
          body: "一人点 CREATE ROOM 生成 6 位房间码（例如 K7M9P2）甩给队友；另一人输码点 JOIN ROOM。进同一间房后，两人都点 I'M READY! 立即发车。",
        },
      ],
      lobbySimTitle: "房间大厅体验卡",
      createRoomBtn: "CREATE ROOM",
      joinRoomBtn: "JOIN ROOM",
      readyBtnIdle: "点我模拟 I'M READY!",
      readyBtnDone: "已准备！准备发车 →",
      copiedTag: "已生成示例房间码",
      joinSuccess: "已与队友在房间 {code} 会合！",
    },
    draftSection: {
      title: "4 道风格快问 + 开工前最后预览（还不计时！）",
      desc: "不用会写代码也不用懂迷宫理论，回答 4 个直觉问题，AI 帮你搭好首版地基。",
      dgTitle: "风格快问模拟器（点选选项试试手感）",
      dgProgress: "第 {n} / 4 题",
      dgAiHeading: "AI 懂你意思啦：",
      dgConfirmBtn: "LET'S BUILD!",
      dgConfirmNote: "点它后，游戏会根据你的设定生成并校验首版可通关地图（每道题都能选 Any is fine!，也可以手动微调 Difficulty 和 Map）。",
      entryTitle: "入场预览页：工作台直接嵌在游戏页里！",
      entryBullets: [
        {
          req: "optional" as const,
          text: "在进场前觉得首版不合胃口？放心猛点「换一张地图」，这一步不计时，满意为止！",
        },
        {
          req: "required" as const,
          text: "选好这局要用的界面和对话语言（中文 / English），一旦开局本轮就不能再换语言。",
        },
        {
          req: "required" as const,
          text: "确认无误再点「开始共创」：当前预览图锁定为 Stage 1，20 分钟倒计时正式开始！",
        },
      ],
      entryPreviewLabel: "模拟入场卡片",
      entryLangLabel: "本轮会话语言（开局锁定）",
      entryRegenBtn: "换一张地图（不计时）",
      entryRegenCount: "已免费重抽 {n} 次，Timer 仍是 20:00！",
      entryStartBtn: "开始共创（启动 20:00）",
      entryStartedMsg: "Stage 1 已就位，20 分钟计时启动！请看下方工作台演示 →",
    },
    workbenchSection: {
      title: "核心舞台：AI 共创工作台怎么玩？",
      desc: "工作台直接嵌在游戏页面内，不用切去别的窗口找半天。下面三个标签页都能直接点着玩！",
      tabs: [
        { id: "overview" as const, label: "① 三栏总览 & 点字看路线" },
        { id: "proposal" as const, label: "② 让 AI 出方案（A/B 二选一）" },
        { id: "editor" as const, label: "③ 手动画笔 & 试玩定稿" },
      ],
      overview: {
        historyTitle: "左栏：地图存档 (Stage 历史)",
        historyNote: "每次保存或采纳修改都会留下新 Stage，不会丢档。随时点过去看，也能点「接着这一版改」或直接拿任意历史 Stage 定稿！",
        chatTitle: "中栏：共创聊天 & 下划线路线指引",
        chatPromptHint: "试着点下面带下划线的文字，右侧地图会立刻亮出路线：",
        chatBefore: "现在 B1 和 T1 之间那堵墙让开局有点绕；你可以点 ",
        chatLink1: "打通上路走廊 (2,5)→(2,10)",
        chatMid: " 看看顺畅路线，或者保留下半区的 ",
        chatLink2: "南侧绕行通道 (4,4)→(6,6)",
        chatAfter: " 增加推箱迂回感。",
        progressBtn: "展开看看：共创进度 (可选)",
        progressBody: "这里收纳着 AI 对你偏好的小猜测，以及还没聊完的话题。不看也不影响改图，随缘用即可～",
        mapTitle: "右栏：12×10 实时地图预览",
        routeActiveHint: "已高亮路线上的格子（真实工作台还会画出箭头指引）！再点一次可取消。",
      },
      proposal: {
        switchLabel: "请 AI 出个方案",
        switchOn: "已开启：下一条消息会出 A/B 方案",
        switchOff: "已关闭：普通聊天讨论",
        switchTip: "觉得光聊不够直观？打开左下角这个开关再发消息，AI 会给你两个不同改法让你挑（A 或 B）！",
        binaryPrompt: "想要哪一种改法方向？选完我再帮你做预览：",
        optionA: "A：加一点水域和中部石墙，收窄节奏",
        optionB: "B：拆掉右下角两块石墙，空间更开阔",
        previewTitle: "地图修改提案预览",
        previewDiffNote: "黄色边框标出了会改动的格子，并且已经自动测过一定能通关！决定权在你：",
        acceptBtn: "就用这个，存成新版本",
        rejectBtn: "这次先不用",
        acceptedMsg: "已采纳并存成新 Stage！不喜欢还能随时切回历史存档。",
        rejectedMsg: "已拒绝提案，地图原封不动保持原样！",
        boundaryTitle: "超重要的权限分工（别让 AI 干它干不了的活！）",
        boundaryAi: "AI 只能帮你改：内部石墙 (#) 和水域 (~)",
        boundaryHuman: "必须你自己用画笔改：移动玩家 (P)、箱子 (B1/B2)、目标 (T1/T2)",
      },
      editor: {
        paletteTitle: "动手改改：先选画笔，再点右侧地图格子",
        brushes: [
          { tile: ".", label: "地面" },
          { tile: "#", label: "石墙" },
          { tile: "@", label: "水域" },
          { tile: "p", label: "玩家" },
          { tile: "s", label: "箱子" },
          { tile: "t", label: "目标" },
        ],
        resetBtn: "还原示例地图",
        ruleOk: "地图体检通过！外墙封闭 · 1 个玩家 · 箱子与目标数量一致（各 {n} 个）。",
        ruleWarnOpenWall: "小心！最外圈必须全是石墙 (#) 围死，不能用地面或水域开口。",
        ruleWarnPlayer: "规则要求：地图里必须正好有 1 个玩家 (P)，现在有 {n} 个。",
        ruleWarnBox: "规则要求：箱子 (B) 数量须为 1~2 个，且和目标点 (T) 一样多（当前箱子 {b} 个 / 目标 {t} 个）。",
        actionsTitle: "改完之后怎么走？",
        playtestTitle: "下场试试这一版",
        playtestDesc: "变身小狐狸用 WASD 亲自走一趟！必须先「给这版存个档」或撤销未保存草稿才能试玩。",
        finalizeTitle: "就选这一版 → 给队友留句话",
        finalizeDesc: "20 分钟内挑定你最满意的一版（任意历史 Stage 都行），点「就选这一版」冻结编辑，再写一句给对手的话并提交，关卡才会送回游戏！",
      },
    },
    showdownSection: {
      title: "终局大戏：30 秒青蛙挑战 & 赛后小反馈",
      desc: "双方都提交完关卡和留言后，互换地图，真正紧张刺激的 30 秒来了！",
      timerTitle: "模拟体验：30 秒极速闯关倒计时",
      timerStart: "开始模拟倒数",
      timerPause: "暂停",
      timerReset: "重置 30s",
      timerNote: "真实对局里，只有你进入画面并拿到操作权才会开始走表；超时会锁住操作并记为超时，所以尽量 30 秒内搞定！",
      frogControlsTitle: "记住青蛙手势：↑ ↓ ← → 推箱子，R 一键重开！",
      resultTitle: "双栏战绩揭晓 (Match Results)",
      resultLeftTag: "你的关卡（由队友挑战）",
      resultRightTag: "队友的关卡（由你挑战）",
      resultSolved: "已通关 · 19.4s · 22 步",
      resultTimedOut: "超时未完 · 30.0s · 31 步",
      resultNoteLeft: "你的留言：「别被上边那池水骗了，往右拐有近道！」",
      resultNoteRight: "队友留言：「表面看着简单，第二个箱子小心别推墙角～」",
      wrapupTitle: "最后一步：赛后小反馈（必经收工）",
      wrapupBody: "看完战绩别急着关页面！点继续进入简短的赛后小反馈，填完提交回主菜单，这一局才算圆满收工。",
    },
    cheatSection: {
      title: "一页带走：必经 vs 可选速查表",
      requiredTitle: "必经主线（缺一不可）",
      requiredList: [
        "主菜单点 Join game",
        "填完 6 题开局小档案，回游戏点 CONTINUE",
        "建房或输 6 位房间码进同一房，双方点 I'M READY!",
        "回答 4 道风格快问并点 LET'S BUILD!",
        "选定本轮语言并点「开始共创」（启动 20 分钟计时）",
        "在 20 分钟内点「就选这一版」定稿并写下给对手的留言",
        "等待对手交卷后，用青蛙（方向键 + R）在 30 秒内挑战对手关卡",
        "查看战绩与彼此留言，填完赛后小反馈回到主菜单",
      ],
      optionalTitle: "可选玩法 & 省心小妙招",
      optionalList: [
        "主菜单 Try it：随时单人热身推两把，不限时",
        "4 道快问不想纠结？可以选 Any is fine!，也能手动调 Difficulty / Map",
        "进入共创前：点「换一张地图」随便重抽，不耗共创时间",
        "共创阶段不强制聊天或开方案：既可纯手动画笔改图，也可开「请 AI 出个方案」做 A/B 选择",
        "随时点 AI 消息里的下划线，在右侧地图亮出路线提示",
        "随时点「下场试试这一版」用狐狸（WASD）试走，也能随时回退或直接选任意历史 Stage 定稿",
        "平时想自己慢慢琢磨 AI 共创？直接打开 /cocreation/ 就能无倒计时自由练手！",
      ],
      ctaGame: "回到游戏开玩",
      ctaSandbox: "去自由练手 (/cocreation/)",
    },
  },
  en: {
    eyebrow: "SOKOBAN AI DEMO · PLAYER GUIDE",
    title: "Sokoban Co-Create & Swap: Adventure Handbook",
    subtitle: "Team up with an AI sidekick to craft a clever puzzle for another player, then race their level in 30 seconds!",
    backToGame: "Back to Game",
    openSandbox: "Untimed Solo Sandbox",
    langZh: "中文",
    langEn: "English",
    filterLabel: "Show:",
    filterAll: "All Steps",
    filterRequired: "Required Only",
    filterOptional: "Optional & Tips",
    badgeRequired: "Required",
    badgeOptional: "Optional",
    navItems: [
      { id: "sec-cast", label: "01 Cast & Controls" },
      { id: "sec-roadmap", label: "02 Full Roadmap" },
      { id: "sec-prematch", label: "03 Menu & Room" },
      { id: "sec-draft", label: "04 Style & Launch" },
      { id: "sec-workbench", label: "05 Co-Creation Lab" },
      { id: "sec-showdown", label: "06 30s Showdown" },
      { id: "sec-cheatsheet", label: "07 Cheat Sheet" },
    ],
    castSection: {
      title: "Meet Your Two Pixel Heroes (and Their Controls)",
      desc: "Watch your fingers! The Fox tests your own creations, while the Frog tackles your partner's puzzle — they use different movement keys.",
      foxName: "The Fox · Your Playtester",
      foxRole: "Playtesting your own Stages & Try it warm-ups",
      foxKeysHint: "W / A / S / D to move · R to restart",
      foxJoke: "The Fox scouts your own backyard: test your traps before handing them to your partner!",
      frogName: "The Frog · 30s Speedrunner",
      frogRole: "Playing your partner's finished level",
      frogKeysHint: "Arrow Keys ↑ ↓ ← → to move · R for instant restart",
      frogJoke: "When the swap begins, you hop in as this Frog — keep your hand on the Arrow keys and go!",
      tilesTitle: "5 Tiles You'll See on Every 12×10 Map",
      tiles: [
        { kind: "box" as const, name: "Box (B1 / B2)", rule: "Push boxes forward — no pulling, and don't wedge them in corners!" },
        { kind: "target" as const, name: "Target (T1 / T2)", rule: "Park every box on a target tile to clear the level." },
        { kind: "water" as const, name: "Water (~)", rule: "Splash hazard: neither players nor boxes can cross water." },
        { kind: "wall" as const, name: "Stone Wall (#)", rule: "Blocks movement and seals the outer border of the room." },
        { kind: "grass" as const, name: "Floor (.)", rule: "Safe tiles to walk and push crates across." },
      ],
      timersTitle: "Two Timers — Know Exactly When the Clock Starts",
      timer20Title: "Co-Creation Lab · 20 Minutes",
      timer20Badge: "Starts on \"Enter Co-Creation\"",
      timer20Body: "Previewing your starting map or clicking Regenerate is 100% untimed! The 20-minute clock only starts once you pick your language and enter the Lab.",
      timer30Title: "Partner Showdown · 30 Seconds",
      timer30Badge: "Starts when Frog has control",
      timer30Body: "Once your partner's level finishes loading and you can move the Frog, you get 30 seconds. Mess up a push? Tap R immediately to reset!",
    },
    roadmapSection: {
      title: "Your 9-Step Adventure Map",
      desc: "Gold badges mark Required mainline stops; mint tags show Optional perks and shortcuts. Click any stop to jump straight there!",
    },
    prematchSection: {
      title: "Getting Started: Menu, Quick Check-in & Room Code",
      desc: "Heads up: the Main Menu now has 3 clean buttons (no Server button anymore!). Hit Join game to jump straight into a match.",
      menuCardTitle: "Interactive Main Menu (Click each button to inspect)",
      menuDisclaimer: "Footer note: The server records level runs and completion stats, with no personal privacy collected.",
      checkinTitle: "Two Quick Required Stops Before Building",
      checkinSteps: [
        {
          req: "required" as const,
          title: "1. Quick Check-in Card (6 Items)",
          body: "After clicking Join game, a new tab opens with 6 short prompts (nickname tag + quick background). Submit it, switch back, and hit CONTINUE.",
        },
        {
          req: "required" as const,
          title: "2. Create / Join Room & Ready Up",
          body: "One player clicks CREATE ROOM to get a 6-char code (e.g. K7M9P2); the other enters it and hits JOIN ROOM. Both click I'M READY! to start.",
        },
      ],
      lobbySimTitle: "Lobby Card Preview",
      createRoomBtn: "CREATE ROOM",
      joinRoomBtn: "JOIN ROOM",
      readyBtnIdle: "Test I'M READY!",
      readyBtnDone: "Ready! Launching match →",
      copiedTag: "Sample code generated",
      joinSuccess: "Paired up inside room {code}!",
    },
    draftSection: {
      title: "4 Style Questions + Untimed Map Preview",
      desc: "No puzzle theory needed — pick how you want your level to feel, and AI will sketch your starting blueprint.",
      dgTitle: "4-Question Style Mini-Simulator (Try clicking!)",
      dgProgress: "{n} of 4",
      dgAiHeading: "AI'S IDEA:",
      dgConfirmBtn: "LET'S BUILD!",
      dgConfirmNote: "Generates and verifies a solvable starting map (picking Any is fine! or tweaking Difficulty/Map manually is totally optional).",
      entryTitle: "Pre-Lab Preview: Everything Runs Right Inside the Game Tab!",
      entryBullets: [
        {
          req: "optional" as const,
          text: "Not vibing with the first map? Hit Regenerate as many times as you want — no timer runs here!",
        },
        {
          req: "required" as const,
          text: "Choose your session language (English / 中文). It locks once co-creation starts.",
        },
        {
          req: "required" as const,
          text: "Click Start Co-Creation when ready: your preview locks in as Stage 1 and the 20-minute timer begins!",
        },
      ],
      entryPreviewLabel: "Entry Gate Preview",
      entryLangLabel: "Session Language (locks on start)",
      entryRegenBtn: "Regenerate Map (Untimed)",
      entryRegenCount: "Rerolled {n}x — timer is still 20:00!",
      entryStartBtn: "Start Co-Creation (Starts 20:00)",
      entryStartedMsg: "Stage 1 locked and 20m clock rolling! Try the Lab demo below →",
    },
    workbenchSection: {
      title: "The Main Event: Inside the Co-Creation Lab",
      desc: "The Lab embeds right inside the game page — no hunting for another window. Click through all 3 interactive tabs below!",
      tabs: [
        { id: "overview" as const, label: "1. 3-Pane View & Route Hints" },
        { id: "proposal" as const, label: "2. AI Plan Switch (A/B)" },
        { id: "editor" as const, label: "3. Brush Edit & Finalize" },
      ],
      overview: {
        historyTitle: "Left: Stage History (Saved Snapshots)",
        historyNote: "Every save or accepted AI edit becomes an immutable Stage. Inspect older Stages anytime, branch from one, or even finalize an older Stage directly!",
        chatTitle: "Center: Co-Creation Chat & Clickable Route Hints",
        chatPromptHint: "Click the underlined route phrases below to light up the path on the map:",
        chatBefore: "The wall between B1 and T1 creates a detour right now. Click ",
        chatLink1: "open upper path (2,5)→(2,10)",
        chatMid: " to inspect the direct line, or keep the ",
        chatLink2: "south loop (4,4)→(6,6)",
        chatAfter: " for extra box maneuvering.",
        progressBtn: "Peek Inside: Co-Creation Progress (Optional)",
        progressBody: "Shows AI's tentative guesses about your design style and open topics. Handily tucked away — completely optional to use.",
        mapTitle: "Right: Live 12×10 Map View",
        routeActiveHint: "Route tiles highlighted (the real Lab also draws arrows)! Click again to clear.",
      },
      proposal: {
        switchLabel: "Ask AI for a Plan",
        switchOn: "ON: Next message yields A/B options",
        switchOff: "OFF: Casual chat mode",
        switchTip: "Want concrete map edits? Flip this switch on before sending a message and AI will offer two distinct directions (A or B)!",
        binaryPrompt: "Which direction should we preview?",
        optionA: "A: Add water & mid walls to tighten the route",
        optionB: "B: Remove lower-right walls for an open yard",
        previewTitle: "Suggested Map Proposal",
        previewDiffNote: "Gold-bordered tiles show exact changes — already verified solvable! You always have the final say:",
        acceptBtn: "Use This & Save Stage",
        rejectBtn: "Skip This One",
        acceptedMsg: "Adopted as a new Stage! You can still switch back to earlier Stages anytime.",
        rejectedMsg: "Proposal skipped — your map stays untouched!",
        boundaryTitle: "Important Rule: Who Edits What?",
        boundaryAi: "AI can ONLY edit: internal stone walls (#) and water (~)",
        boundaryHuman: "Use your manual brush to move: Player (P), Boxes (B1/B2), or Targets (T1/T2)",
      },
      editor: {
        paletteTitle: "Manual Brush: Pick a tile, then click the 12×10 grid",
        brushes: [
          { tile: ".", label: "Floor" },
          { tile: "#", label: "Wall" },
          { tile: "@", label: "Water" },
          { tile: "p", label: "Player" },
          { tile: "s", label: "Box" },
          { tile: "t", label: "Target" },
        ],
        resetBtn: "Reset Sample Map",
        ruleOk: "Map check passed! Outer walls sealed · 1 Player · {n} Boxes = {n} Targets.",
        ruleWarnOpenWall: "Watch out! The outer border must be sealed completely with Stone Walls (#).",
        ruleWarnPlayer: "Rule check: A level needs exactly 1 Player (P); currently {n}.",
        ruleWarnBox: "Rule check: Need 1–2 Boxes matching Targets (currently {b} boxes / {t} targets).",
        actionsTitle: "Finishing Up Your Level",
        playtestTitle: "Try This Stage",
        playtestDesc: "Playtest as the Fox (WASD + R)! Save or discard unsaved brush edits before launching a test run.",
        finalizeTitle: "Finalize Stage → Leave a Note",
        finalizeDesc: "Pick your favorite saved Stage within 20 min, click Finalize Stage to freeze edits, write a short note for your partner, and submit back to the match!",
      },
    },
    showdownSection: {
      title: "Grand Finale: 30s Frog Showdown & Wrap-up",
      desc: "Once both players finalize and send their notes, your maps swap and the 30-second sprint begins!",
      timerTitle: "Try the Pace: 30-Second Countdown Preview",
      timerStart: "Preview 30s Clock",
      timerPause: "Pause",
      timerReset: "Reset 30s",
      timerNote: "In a real match, the clock only starts once you gain control of the Frog. Time runs out = input locks & run is recorded!",
      frogControlsTitle: "Frog Controls: ↑ ↓ ← → to move & push, R for instant restart!",
      resultTitle: "Match Results (Side-by-Side)",
      resultLeftTag: "YOUR LEVEL (Played by partner)",
      resultRightTag: "PARTNER'S LEVEL (Played by you)",
      resultSolved: "CLEARED · 19.4s · 22 moves",
      resultTimedOut: "TIME UP · 30.0s · 31 moves",
      resultNoteLeft: "Your note: \"Don't trust the top puddle — there's a shortcut on the right!\"",
      resultNoteRight: "Partner's note: \"Looks friendly at first, watch that second box corner!\"",
      wrapupTitle: "One Last Stop: Quick Wrap-up (Required)",
      wrapupBody: "After checking the scores and notes, click Continue to complete the quick wrap-up feedback card and head back to the Main Menu.",
    },
    cheatSection: {
      title: "One-Glance Cheat Sheet: Required vs Optional",
      requiredTitle: "Required Main Quest",
      requiredList: [
        "Click Join game on the Main Menu",
        "Submit the 6-item Quick Check-in card and click CONTINUE",
        "Create or join a 6-char room code, then both click I'M READY!",
        "Answer the 4 quick style questions and click LET'S BUILD!",
        "Pick your language and click Start Co-Creation (starts the 20m timer)",
        "Finalize a Stage within 20m and send a short note to your partner",
        "Play your partner's level as the Frog (Arrow keys + R) within 30s",
        "Check Match Results & notes, then finish the Quick Wrap-up card",
      ],
      optionalTitle: "Optional Perks & Pro Tips",
      optionalList: [
        "Try it on the Main Menu: untimed solo warm-up anytime",
        "Pick Any is fine! on style prompts or tweak Difficulty / Map manually",
        "Hit Regenerate as much as you like before starting co-creation (no timer!)",
        "Chat freely, toggle Ask AI for a Plan for A/B options, or edit directly with the brush",
        "Click underlined route hints in AI chat to highlight paths on the map",
        "Playtest any Stage as the Fox (WASD), or restore / finalize any earlier Stage",
        "Want untimed solo practice anytime? Visit /cocreation/ directly!",
      ],
      ctaGame: "Launch Game",
      ctaSandbox: "Open Solo Sandbox (/cocreation/)",
    },
  },
} as const;
