export type Lang = "zh" | "en";

export const MAP_DRAFT_1: readonly string[] = [
  "#########",
  "#.......#",
  "#.....@.#",
  "#.p.s.t.#",
  "#..@....#",
  "#.......#",
  "#########",
];

export const MAP_DRAFT_2: readonly string[] = [
  "#########",
  "#..#....#",
  "#.....@.#",
  "#.p.s.t.#",
  "#..@....#",
  "#.....#.#",
  "#########",
];

export const MAP_AI_UPGRADED: readonly string[] = [
  "#########",
  "#.......#",
  "#....@..#",
  "#.p.s@t.#",
  "#.......#",
  "#..#....#",
  "#########",
];

export const MAP_PLAYER_TWEAKED: readonly string[] = [
  "#########",
  "#.......#",
  "#....@#.#",
  "#.p.s@..#",
  "#.....t.#",
  "#..#....#",
  "#########",
];

export const MAP_PARTNER_SHOWDOWN: readonly string[] = [
  "#########",
  "#..#....#",
  "#.p.s.t.#",
  "#..@@#..#",
  "#..s..t.#",
  "#.......#",
  "#########",
];

export interface FormalFlowStep {
  num: string;
  label: string;
  detail: string;
}

export const UI_COPY = {
  zh: {
    brandTitle: "30 秒爆笑新手剧场",
    flowBtn: "6 步流程",
    skipToGame: "跳过，直接开玩",
    muteLabel: "静音",
    unmuteLabel: "开启音效",
    playBtn: "播放",
    pauseBtn: "暂停",
    replayChapterBtn: "重播本段",
    replayAllBtn: "重播全部",
    ctaGame: "懂了！回到游戏开玩",
    ctaSandbox: "去真实工作台练手",
    chapters: {
      intro: "① 进房换图",
      cocreate: "② AI 共创",
      showdown: "③ 青蛙 30s 逆袭",
      finale: "④ 战绩收尾",
    },
    subtitles: {
      introLobby: "点 Join game 填完小档案，输 6 位房间码配对准备！",
      introReroll: "进共创点「开始」前随便换初版图——1 秒倒计时都不扣！",
      introStart: "选好语言点「开始共创」，这才正式开启 20 分钟计时。",
      cocreateAi: "AI 可以帮你出 A/B 改造方案——但它只能改石墙与水域！",
      cocreatePlayer: "玩家、箱子、目标位置，只能由你自己亲手调整。",
      cocreateWaterRule: "顺便一提：水域不能放在墙体正下方哦，系统会自动拦住！",
      cocreatePlaytest: "改完下场亲手试通一遍，留句俏皮话就能盖章定稿！",
      showdownSwap: "双方定稿后立刻互换关卡，化身小青蛙迎战！",
      showdownStart: "小青蛙拿到操作权、迈出第一步才开始 30 秒倒数！",
      showdownFreeze: "哎呀把箱子推死角了！别慌，千万别硬等——",
      showdownRewind: "按 R 一秒重开！调整路线继续冲——",
      showdownClutch: "极限踩点绝杀通关！就是这么爽！",
      finaleResults: "互看双方战绩和彼此留言，再填个简短小反馈就圆满收工！",
    },
    badges: {
      roomCode: "房间 K7M9P2 · 双方已准备!",
      clockPaused20: "20:00 暂未计时",
      clockLive20: "19:59 ● 开始计时",
      rerollBtn: "🎲 换一张初版",
      startCoCreateBtn: "▶ 开始共创",
      askAiBtn: "✨ 请 AI 出 A/B 方案",
      waterNopeBtn: "❌ 墙下不能放水！",
      finalizeBtn: "🔒 定稿：敢不敢 30s 过关？",
      swapTitle: "⇄ 关卡互换成功！",
      swapSubtitle: "轮到你的小青蛙拆队友谜题啦！",
      clockPaused30: "00:30.0 · 动手才计时",
      pressRBtn: "按 R 一秒重开！",
      partnerSimTag: "队友玩你的关",
      partnerTimeout: "⏱ 30.0s 超时",
      yourRunTag: "你拆队友的关",
      yourCleared: "✓ 28.6s 通关",
      noteYours: "你的留言：「敢不敢 30s 过关？」",
      notePartner: "队友留言：「小心别推墙角里！」",
    },
    memeTags: {
      cool: "稳得很",
      shock: "卧槽?!",
      smug: "搞点事情",
      nope: "哒咩!",
      star: "稳稳通关!",
      sweat: "寄了!",
      clutch: "起飞!",
      cry: "破防了",
      champ: "装到了",
    },
    modal: {
      title: "正式对局 6 步速览",
      closeLabel: "关闭",
      keyRuleTitle: "通用键位",
      keyRuleBody:
        "小狐狸（试玩自己关）与小青蛙（30 秒拆对手关）均支持 WASD / 方向键移动，R 秒重开。",
      formalFlowSteps: [
        {
          num: "1",
          label: "开局小档案",
          detail: "主菜单点 Join game，去新标签页填完 6 题开局小档案后回游戏点 CONTINUE。",
        },
        {
          num: "2",
          label: "6 位码配对",
          detail: "一人建房领 6 位房间码，另一人输入加入，双方点 I'M READY!。",
        },
        {
          num: "3",
          label: "4 题定初版",
          detail: "答 4 道风格快问生成初版图，点「开始共创」前可无限免费换图（不计时）。",
        },
        {
          num: "4",
          label: "20m AI 共创",
          detail: "开始 20 分钟倒数，可让 AI 出 A/B 方案（仅改墙/水）、手绘、试玩并定稿留言。",
        },
        {
          num: "5",
          label: "30s 青蛙拆关",
          detail: "互换地图后化身小青蛙，动第一步才启动 30 秒倒数，推歪随时按 R 重开。",
        },
        {
          num: "6",
          label: "战绩与小反馈",
          detail: "同屏看双方战绩和彼此留言，填完赛后小反馈点回主菜单收工！",
        },
      ] as readonly FormalFlowStep[],
    },
  },
  en: {
    brandTitle: "30s Comedy Theater",
    flowBtn: "6-Step Flow",
    skipToGame: "Skip & Play",
    muteLabel: "Mute SFX",
    unmuteLabel: "Enable SFX",
    playBtn: "Play",
    pauseBtn: "Pause",
    replayChapterBtn: "Replay Scene",
    replayAllBtn: "Replay All",
    ctaGame: "Got It! Launch Game",
    ctaSandbox: "Try Real AI Lab",
    chapters: {
      intro: "① Join & Reroll",
      cocreate: "② AI Co-Create",
      showdown: "③ Frog 30s Clutch",
      finale: "④ Results",
    },
    subtitles: {
      introLobby: "Click Join game, finish the quick check-in, and pair up with a 6-char code!",
      introReroll: "Reroll your starting map as much as you want before clicking Start — zero timer penalty!",
      introStart: "Pick your language and click Start Co-Creation — now the 20m clock rolls.",
      cocreateAi: "AI suggests A/B twists — but it can ONLY edit stone walls and water!",
      cocreatePlayer: "Only YOU can move the Player, Boxes, and Goals by hand.",
      cocreateWaterRule: "Heads-up: water can't sit directly below a wall — the editor guards that!",
      cocreatePlaytest: "Beat your own map as the Fox, leave a note, and lock it in!",
      showdownSwap: "Both locked in? Levels swap instantly — enter the Frog!",
      showdownStart: "The 30-second clock stays paused until your Frog makes its first move!",
      showdownFreeze: "Oops — pushed a box straight into a dead corner! Don't panic:",
      showdownRewind: "Smash R to reset in 1 frame and go full speedrun mode!",
      showdownClutch: "Buzzer-beater clutch clear! That's the rush!",
      finaleResults: "Compare scores & notes side-by-side, fill the quick wrap-up card, and done!",
    },
    badges: {
      roomCode: "Room K7M9P2 · Both Ready!",
      clockPaused20: "20:00 Paused",
      clockLive20: "19:59 ● Live",
      rerollBtn: "🎲 Reroll Map",
      startCoCreateBtn: "▶ Start Co-Creation",
      askAiBtn: "✨ Ask AI for A/B",
      waterNopeBtn: "❌ No water below wall!",
      finalizeBtn: "🔒 Lock: Beat this in 30s!",
      swapTitle: "⇄ Levels Swapped!",
      swapSubtitle: "Time for your Frog to crack your partner's puzzle!",
      clockPaused30: "00:30.0 · Moves start clock",
      pressRBtn: "Tap R to instant reset!",
      partnerSimTag: "Partner on Yours",
      partnerTimeout: "⏱ 30.0s Time Up",
      yourRunTag: "You on Partner's",
      yourCleared: "✓ 28.6s Cleared",
      noteYours: "Your note: \"Beat this in 30s!\"",
      notePartner: "Partner: \"Watch that corner!\"",
    },
    memeTags: {
      cool: "Chilling",
      shock: "WAIT WHAT?!",
      smug: "Hehehe",
      nope: "Nope!",
      star: "EZ Clear!",
      sweat: "R.I.P.",
      clutch: "LET'S GO!",
      cry: "Pain...",
      champ: "Too Good",
    },
    modal: {
      title: "Full Match 6-Step Overview",
      closeLabel: "Close",
      keyRuleTitle: "Controls",
      keyRuleBody:
        "Both Fox (own playtests) and Frog (30s opponent challenge) use WASD / Arrow keys + R to restart.",
      formalFlowSteps: [
        {
          num: "1",
          label: "Quick Check-in",
          detail: "Click Join game, finish the 6-item check-in tab, and hit CONTINUE.",
        },
        {
          num: "2",
          label: "6-Char Room",
          detail: "Create or join a 6-char room code, then both click I'M READY!.",
        },
        {
          num: "3",
          label: "4 Style Picks",
          detail: "Answer 4 quick style questions; rerolling drafts before Start is untimed.",
        },
        {
          num: "4",
          label: "20m AI Lab",
          detail: "Starts the 20-min timer — get AI A/B plans (walls/water only), edit, playtest & lock.",
        },
        {
          num: "5",
          label: "30s Frog Swap",
          detail: "Swap levels and race your partner's puzzle as the Frog (R resets instantly).",
        },
        {
          num: "6",
          label: "Results & Wrap-up",
          detail: "Compare scores & notes side-by-side, fill the quick wrap-up card, and finish!",
        },
      ] as readonly FormalFlowStep[],
    },
  },
} as const;

export type SubtitleKey = keyof typeof UI_COPY.zh.subtitles;
export type BadgeKey = keyof typeof UI_COPY.zh.badges;
export type MemeTagKey = keyof typeof UI_COPY.zh.memeTags;
