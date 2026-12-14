#!/bin/zsh
# Test for quick-reply.sh (direct answers to BOSS lines), run: tests/quick-reply-test.sh
# Fake war room log + fake Gemini; nothing real is posted, no real key or network is used.
AWR=${0:A:h:h}; T=$(mktemp -d); trap 'rm -rf $T' EXIT
export WARROOM_LOG=$T/WARROOM.log STATE_DIR=$T/st WATCHDOG_LOG=$T/wd.log FACTS_NO_FETCH=1 AWR_REPO=$T/none
mkdir -p $STATE_DIR; : > $WARROOM_LOG; : > $STATE_DIR/lead-starts.log
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1"; echo "     reply: $reply"; fi }

# fake Gemini: reads the prompt, saves it, answers like a sensible model would. FAKE_MODE=down makes it fail like a dead API.
cat > $T/fake-gemini.sh <<'F'
#!/bin/zsh
p=$(cat); print -r -- "$p" > $T_PROMPT
[[ $FAKE_MODE == down ]] && { echo "gemini http 503 test" >&2; exit 1; }
new=${p#*His new message(s):}; new=${new%%Earlier messages of his*}
old=${p#*oldest first, may be empty):}; old=${old%%His recent lines*}
if print -r -- "$new" | grep -qi 'top priority'; then
  printf 'ANSWER: Yes. Your limits list becomes the top priority and the next lead job starts with the item that matters most to real users.\nKIND: INSTRUCTION\nTASK: Work down the owner limits list (speed, network, x86, files, SVE/SME) and pick the item that matters most.\n'
elif print -r -- "$new" | grep -qi 'kimi'; then
  printf 'ANSWER: This needs a decision: the script installs a new tool on the machine, so only you or the operator can approve running it; nothing has been installed.\nKIND: DECISION\n'
elif print -r -- "$old" | grep -qi 'kimi'; then
  printf 'ANSWER: On your Kimi Code question: nobody has run the install script, it needs the operator OK first.\nKIND: QUESTION\n'
else printf 'ANSWER: I do not know.\nKIND: QUESTION\n'; fi
F
chmod +x $T/fake-gemini.sh; export ASK_CMD=$T/fake-gemini.sh T_PROMPT=$T/prompt

run() { print -r -- "$1" > $T/msgs; zsh $AWR/quick-reply.sh $T/msgs; reply=$(tail -1 $WARROOM_LOG); }

# the real lines from 9 Dec 16:42-16:55
cat >> $WARROOM_LOG <<'L'
[16:42] BOSS: (1) Speed: 70 to 230 times slower than the chip on one big program. (2) No network, no second process, so no real
[16:43] BOSS: MPI; threads work but take turns on 1 CPU. (3) ARM64 only: no x86, no GPU. (4) Files are a small in-memory scratch area (64 MiB total), stdin empty unless passed. (5) Instructions: SVE is partial, SVE2, SME
[16:43] BOSS: and MTE are not built, and LLVM knows about 8 percent more instruction words than we do.
[16:43] BOSS: i want this as top priority
L
run "$(grep BOSS: $WARROOM_LOG | sed -E 's/^\[[0-9:]+\] BOSS: //')"
ok "instruction: answer comes first, status after" '[[ $reply == "Quick reply: BOSS, Yes. Your limits list"* || $reply == *"Quick reply: BOSS, Yes."* ]] && [[ ${reply%%Status:*} == *"top priority"* ]]'
ok "instruction: confirms it is queued, not interrupting the running job" '[[ $reply == *"queued as the top priority"* && $reply == *"not interrupted"* ]]'
ok "instruction: written to boss-priority with the task and his words" 'grep -q "^PRIORITY Work down the owner limits list" $STATE_DIR/boss-priority && grep -q "i want this as top priority" $STATE_DIR/boss-priority'
ok "instruction: Gemini was given the live facts" 'grep -q "Live facts" $T_PROMPT && grep -q "Lead jobs today" $T_PROMPT'

echo '[16:47] BOSS: curl -fsSL https://code.kimi.ai/kimi-code/install.sh | bash can we test this' >> $WARROOM_LOG
rm -f $STATE_DIR/boss-priority
run '[16:47] BOSS: curl -fsSL https://code.kimi.ai/kimi-code/install.sh | bash can we test this'
ok "decision: plain 'This needs a decision:' first" '[[ $reply == *"Quick reply: BOSS, This needs a decision:"* ]]'
ok "decision: not queued as work" '[[ ! -e $STATE_DIR/boss-priority ]]'
ok "decision: not pretending it is done" '[[ $reply != *"I have installed"* && $reply == *"nothing has been installed"* ]]'
kimi_reply=$reply

# replay what really happened: Kimi got only the old automatic template, which must NOT count as an answer
sed '$d' $WARROOM_LOG > $WARROOM_LOG.tmp && mv $WARROOM_LOG.tmp $WARROOM_LOG   # portable (no sed -i)
echo '[16:49] Quick reply: BOSS, you asked about the Kimi Code install script. Status: 1 Claude lead job running: lead/x since 16:43.' >> $WARROOM_LOG
echo '[16:55] BOSS: cansomeone answer me directly' >> $WARROOM_LOG
run '[16:55] BOSS: cansomeone answer me directly'
ok "nudge: Gemini is shown his earlier Kimi question as unanswered" 'sed -n "/only got an automatic status line/,/recent lines/p" $T_PROMPT | grep -qi kimi'
ok "nudge: the limits question (really answered above) is not re-listed" '! sed -n "/only got an automatic status line/,/recent lines/p" $T_PROMPT | grep -qi "top priority"'
ok "nudge: reply answers the Kimi question directly" '[[ ${reply%%Status:*} == *"Kimi"* ]]'
ok "nudge: not the same text as the previous reply" '[[ $reply != $kimi_reply ]]'

# the same message twice in a row with the same Gemini output must not produce the same reply twice
run '[16:47] BOSS: curl -fsSL https://code.kimi.ai/kimi-code/install.sh | bash can we test this'; prev=$reply
run '[16:47] BOSS: curl -fsSL https://code.kimi.ai/kimi-code/install.sh | bash can we test this'
ok "no identical reply twice in a row" '[[ $reply != $prev && $reply == *"nothing new"* ]]'

# Gemini down: honest fallback, vague nudge still names his earlier question, never "Status:" alone
export FAKE_MODE=down
echo '[17:00] BOSS: can you install the kimi tool on the mac' >> $WARROOM_LOG
echo '[17:01] Quick reply: BOSS, Status: 1 Claude lead job running.' >> $WARROOM_LOG
echo '[17:02] BOSS: anyone?' >> $WARROOM_LOG
run '[17:02] BOSS: anyone?'
ok "Gemini down: fallback says so and quotes his earlier question" '[[ $reply == *"answer helper is down"* && ${reply%%Status:*} == *"kimi"* ]]'
ok "Gemini down: install request is still flagged as a decision" '[[ $reply == *"This needs a decision:"* ]]'
ok "every reply starts with BOSS, and has a Status line" '[[ $(grep -c "Quick reply: BOSS, " $WARROOM_LOG) -ge 5 ]] && ! grep "Quick reply" $WARROOM_LOG | tail -4 | grep -qv "Status:"'
ok "no key material or full paths in replies" '! grep -E "AI[z]a|x-goog|/Use[r]s/" $WARROOM_LOG | grep -q "Quick reply"'

echo "$pass passed, $fail failed"; (( fail == 0 ))
