import * as React from "react";
import { AnimatePresence, motion } from "motion/react";
import type { AssistantStore } from "@/state/useAssistantState";

/**
 * Unified 2D ASCII Guide Figure modeled directly on DeadCode's purple-shroud +
 * lime-skull mascot with animated spread fingers & wrist seamlessly tucked into
 * the cloak sleeve at the bottom-right corner.
 */
interface GuideRow {
  hand: string;
  handPurple?: boolean;
  cloakL: string;
  facePre?: string;
  eyesMid?: string;
  facePost?: string;
  cloakR: string;
}

const HAND_POSES: { text: string; purple?: boolean }[][] = [
  // Frame 0: Splayed waving fingers connected seamlessly into sleeve
  [
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "  \\  |   |  /  . " },
    { text: "   \\ \\   | /  /  " },
    { text: " .  \\!GGGGGG!/   " },
    { text: "  \\  !GGGGGG!    " },
    { text: "   'GGGGGGGG!    " },
    { text: "    .:GGGGGG:.   " },
    { text: "     ..::::::::::", purple: true },
    { text: "      '::::::::::", purple: true },
    { text: "       .:::::::::", purple: true },
  ],
  // Frame 1: Upright open palm
  [
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "   \\  |  |  /  . " },
    { text: "    \\ |  | /  /  " },
    { text: "  . !GGGGGG!/    " },
    { text: "  !\\!GGGGGG!     " },
    { text: "    'GGGGGG!     " },
    { text: "    .:GGGGGG:.   " },
    { text: "     ..::::::::::", purple: true },
    { text: "      '::::::::::", purple: true },
    { text: "       .:::::::::", purple: true },
  ],
  // Frame 2: Tilted right curl
  [
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "     . / | | \\   " },
    { text: "    / /  | |  \\  " },
    { text: "    !GGGGGG!  .  " },
    { text: "    !GGGGGG! /   " },
    { text: "    !GGGGGGG'    " },
    { text: "    .:GGGGGG:.   " },
    { text: "     ..::::::::::", purple: true },
    { text: "      '::::::::::", purple: true },
    { text: "       .:::::::::", purple: true },
  ],
  // Frame 3: Pointing emphasis toward left panels
  [
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: "                 " },
    { text: " <==\\ |  | /     " },
    { text: "  --\\ \\  | /     " },
    { text: "    !GGGGGG!     " },
    { text: "    !GGGGGG!     " },
    { text: "    'GGGGGGG!    " },
    { text: "    .:GGGGGG:.   " },
    { text: "     ..::::::::::", purple: true },
    { text: "      '::::::::::", purple: true },
    { text: "       .:::::::::", purple: true },
  ],
];

const BODY_ROWS: Omit<GuideRow, "hand" | "handPurple">[] = [
  { cloakL: "      ..::dMMMMMb::..      ", cloakR: "" },
  { cloakL: "   .:dMMMMMMMMMMMMMMMb:.   ", cloakR: "" },
  { cloakL: "  :dMM0", facePre: "GGGGGGGGGGGGG", cloakR: "0MMb:  " },
  { cloakL: " :MMG::", facePre: "::::GGGGG::::", cloakR: "::GMM: " },
  { cloakL: " !M0::;", facePre: "...;G000G;...", cloakR: ";::0M! " },
  { cloakL: " !M0:::", facePre: "   ", eyesMid: " G0G ", facePost: "   ", cloakR: ":::0M! " },
  { cloakL: " !MG:::", facePre: ":: .GG0GG. ::", cloakR: ":::GM! " },
  { cloakL: "  dMG::", facePre: "::GGG000GGG::", cloakR: "::GMb  " },
  { cloakL: "  dMG::", facePre: ":Gf;:::::;fG:", cloakR: "::GMb  " },
  { cloakL: " .:0G::", facePre: "GGGGGGGGGGGGG", cloakR: "::G0:. " },
  { cloakL: ".::::::", facePre: "GGf!:::::!fGG", cloakR: "::::::." },
  { cloakL: ":::::::", facePre: "::!GGGGGGG!::", cloakR: ":::::::" },
  { cloakL: ":::::::", facePre: "   :0GGG0:   ", cloakR: ":::::::" },
  { cloakL: ":::::::", facePre: "    f!:!f    ", cloakR: ":::::::" },
  { cloakL: ":::::::", facePre: "     :::     ", cloakR: ":::::::" },
  { cloakL: "::::::::::::::::::::::::::::", cloakR: "" },
  { cloakL: ":::::::::::::::::::::::::::::", cloakR: "" },
  { cloakL: "::::::::::::::::::::::::::::::", cloakR: "" },
  { cloakL: ":::::::::::::::::::::::::::::::", cloakR: "" },
];

interface TourStep {
  title: string;
  body: string;
  targetName: string;
}

const TOUR_STEPS: TourStep[] = [
  {
    title: "ОБУЧЕНИЕ · 1 / 9",
    body: "Привет! Я помогу быстро разобраться в консоли RushCode & Rush Royale AI. Это займёт меньше минуты.",
    targetName: "none",
  },
  {
    title: "ОБУЧЕНИЕ · 2 / 9",
    body: "Слева — проводник файлов: Combat.py, AutoFarm.py, Overlay.py, Analytics.py, Tools.py. Под ними — профили, хоткеи, Telegram и Theme.py.",
    targetName: "explorer",
  },
  {
    title: "ОБУЧЕНИЕ · 3 / 9",
    body: "Здесь список модулей выбранного файла. Тумблер справа мгновенно включает модуль, а клик открывает его панель справа.",
    targetName: "modules",
  },
  {
    title: "ОБУНИЕ · 4 / 9".replace("ОБУНИЕ", "ОБУЧЕНИЕ"),
    body: "Справа — живая арена 3×5 с ESP-стрелками и Совет ИИ, либо код-карточки настроек выбранного модуля.",
    targetName: "inspector",
  },
  {
    title: "ОБУЧЕНИЕ · 5 / 9",
    body: "Горячие клавиши F6–F10 всегда видны на строках модулей: F8 выполняет лучший ход ИИ, а F10 / Esc мгновенно тормозит авто-пилот.",
    targetName: "modules",
  },
  {
    title: "ОБУЧЕНИЕ · 6 / 9",
    body: "Ctrl + F открывает поиск grep по всем модулям и настройкам сразу (поддерживает регистр Aa и регулярные выражения .*).",
    targetName: "grep",
  },
  {
    title: "ОБУЧЕНИЕ · 7 / 9",
    body: "В правом верхнем углу — статус захвата WinRR.exe, активный архетип колоды (Культист/Танцовщица...) и палитра Ctrl+K.",
    targetName: "topright",
  },
  {
    title: "ОБУЧЕНИЕ · 8 / 9",
    body: "Мини-HUD можно перетаскивать в любой угол экрана и быстро запускать слияние ИИ или Авто-фарм поверх игры.",
    targetName: "hud",
  },
  {
    title: "ОБУЧЕНИЕ · 9 / 9",
    body: "Вот и всё! Чтобы пройти обучение ещё раз, включи «Обучение = true» в Config.py → Menu. Удачи на волнах!",
    targetName: "none",
  },
];

export function OnboardingTour({ store }: { store: AssistantStore }) {
  const [frame, setFrame] = React.useState(0);

  React.useEffect(() => {
    if (!store.tutorialActive) return;
    const id = window.setInterval(() => setFrame((f) => (f + 1) % HAND_POSES.length), 230);
    return () => window.clearInterval(id);
  }, [store.tutorialActive]);

  if (!store.tutorialActive) return null;

  const stepIndex = Math.max(0, Math.min(TOUR_STEPS.length - 1, store.tutorialStep - 1));
  const step = TOUR_STEPS[stepIndex]!;
  const isLast = store.tutorialStep >= 9;
  const pose = HAND_POSES[frame]!;

  return (
    <AnimatePresence>
      <div className="pointer-events-none fixed inset-0 z-50 flex items-center justify-center">
        {/* Centered DeadCode Onboarding Tooltip Card */}
        <motion.div
          key={store.tutorialStep}
          initial={{ opacity: 0, y: 8, scale: 0.97 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -6 }}
          transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
          className="pointer-events-auto relative z-20 flex w-[348px] max-w-[90vw] flex-col gap-3 rounded-[10px] border border-[var(--dc-border-strong)] bg-[#0C1211] p-4 shadow-[0_24px_64px_rgba(0,0,0,0.85)]"
        >
          <div className="font-mono-num text-[10px] font-semibold uppercase tracking-[0.14em] text-[var(--dc-accent)]">
            {step.title}
          </div>
          <p className="text-[13px] leading-relaxed text-[var(--dc-ink-100)]">
            {step.body}
          </p>
          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={store.skipTutorial}
              className="cursor-pointer border-0 bg-transparent px-1 py-1 text-[12px] text-[var(--dc-ink-300)] hover:text-[var(--dc-ink-100)]"
            >
              Пропустить
            </button>
            <button
              type="button"
              onClick={store.nextTutorialStep}
              className="h-8 cursor-pointer rounded-[6px] bg-[var(--dc-accent)] px-4 text-[12px] font-semibold text-[#050808] hover:opacity-90"
            >
              {isLast ? "Готово" : "Дальше"}
            </button>
          </div>
        </motion.div>

        {/* Bottom-Right Unified Purple-Cloak & Lime-Skull ASCII Reaper Guide */}
        <div
          aria-hidden="true"
          className="pointer-events-none fixed right-2 bottom-2 z-30 select-none"
        >
          <pre className="m-0 font-mono-num text-[10.5px] font-bold leading-[1.06] whitespace-pre">
            {BODY_ROWS.map((row, idx) => {
              const handEntry = idx < pose.length ? pose[idx]! : { text: "                 " };
              const isPurpleArm = Boolean(handEntry.purple);
              return (
                <div key={idx}>
                  <span
                    style={{
                      color: isPurpleArm ? "#9333EA" : "#A4EC52",
                      opacity: isPurpleArm ? 0.92 : 1,
                      textShadow:
                        !isPurpleArm && handEntry.text.trim()
                          ? "0 0 8px rgba(164, 236, 82, 0.35)"
                          : undefined,
                    }}
                  >
                    {handEntry.text}
                  </span>
                  <span style={{ color: "#9333EA", opacity: 0.92 }}>{row.cloakL}</span>
                  {row.eyesMid ? (
                    <>
                      <span style={{ color: "#9CE64C" }}>{row.facePre}</span>
                      <span
                        style={{
                          color: "#E879F9",
                          textShadow: "0 0 10px #D946EF",
                        }}
                      >
                        ◉
                      </span>
                      <span style={{ color: "#9CE64C" }}>{row.eyesMid}</span>
                      <span
                        style={{
                          color: "#E879F9",
                          textShadow: "0 0 10px #D946EF",
                        }}
                      >
                        ◉
                      </span>
                      <span style={{ color: "#9CE64C" }}>{row.facePost}</span>
                    </>
                  ) : row.facePre ? (
                    <span style={{ color: "#9CE64C" }}>{row.facePre}</span>
                  ) : null}
                  {row.cloakR ? (
                    <span style={{ color: "#9333EA", opacity: 0.92 }}>{row.cloakR}</span>
                  ) : null}
                </div>
              );
            })}
          </pre>
        </div>
      </div>
    </AnimatePresence>
  );
}
