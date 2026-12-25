import java.util.*; import java.util.function.Predicate;
import forge.*; import forge.ai.*; import forge.card.ICardFace; import forge.deck.Deck; import forge.game.*; import forge.game.card.*; import forge.game.phase.PhaseType;
import forge.game.player.*; import forge.game.spellability.*; import forge.game.zone.ZoneType; import forge.gui.GuiBase; import forge.localinstance.properties.ForgePreferences.FPref; import forge.model.FModel;
public class ForgeCedhProbe {
  static int actions, spells; static boolean rejected;
  static class Ctl extends PlayerControllerAi {
    final Deque<String> script; final String counter;
    Ctl(Game g, Player p, LobbyPlayer lp, List<String> s, String counter){ super(g,p,lp); script=new ArrayDeque<>(s); this.counter=counter; }
    // a step "X" waits for an empty stack; "+X" is played in response, while the stack is not empty
    @Override public List<SpellAbility> chooseSpellAbilityToPlay(){
      Player me=getPlayer(); Game g=me.getGame();
      if(counter!=null && !g.getStack().isEmpty()){
        SpellAbility top=g.getStack().peekAbility();
        if(top.isSpell() && top.getHostCard().getName().equals(counter))
          for(Card c: me.getCardsIn(ZoneType.Hand)) for(SpellAbility sa: c.getSpellAbilities()){
            sa.setActivatingPlayer(me); if(!sa.canPlay()) continue; sa.resetTargets(); sa.getTargets().add(top);
            System.out.println("   ["+me.getName()+"] "+c.getName()+" -> "+counter); return new ArrayList<>(List.of(sa)); }
        return null; }
      if(script.isEmpty()) return null;
      String s=script.peek(); boolean resp=s.startsWith("+"); if(resp) s=s.substring(1);
      if(resp==g.getStack().isEmpty()) return null;
      if(resp && !g.getStack().peekAbility().isTrigger()) return null;
      script.poll();
      for(Card c: me.getCardsIn(ZoneType.Hand)) if(c.getName().equals(s)) for(SpellAbility sa: c.getSpellAbilities()){
        sa.setActivatingPlayer(me); if(sa.canPlay() && ComputerUtilMana.canPayManaCost(sa,me,0,false)){ actions++; spells++; System.out.println("   ["+me.getName()+"] casts "+s); return new ArrayList<>(List.of(sa)); } }
      rejected=true; System.out.println("   ILLEGAL: "+s+" refused by the engine"); return null; }
    @Override public boolean playChosenSpellAbility(SpellAbility sa){ return playWithRollback(sa, null); }
    @Override public String chooseCardName(SpellAbility sa, Predicate<ICardFace> cpp, String v, String m){ return "Storm Crow"; }
  }
  static void run(String label, String lands, String oppHand, List<String> script, String counter){
    actions=spells=0; rejected=false; System.out.println("== "+label);
    List<RegisteredPlayer> ps=new ArrayList<>(); for(int i=0;i<4;i++) ps.add(RegisteredPlayer.forCommander(new Deck()).setPlayer(new LobbyPlayerAi("Seat"+i,null)));
    GameRules r=new GameRules(GameType.Commander); Match mt=new Match(r,ps,"probe"); Game g=new Game(ps,r,mt); g.setAge(GameStage.Play);
    for(int i=0;i<4;i++){ Player p=g.getPlayers().get(i); p.dangerouslySetController(new Ctl(g,p,p.getLobbyPlayer(), i==0?script:List.of(), i==1?counter:null)); }
    String lib="Island;Island;Island;Island;Island;Island;Island;Island;Island;Island;Island;Island";
    GameState st=new GameState();
    st.parse(List.of("turn=1","activeplayer=p0","activephase=MAIN1",
      "p0life=40","p1life=40","p2life=40","p3life=40",
      "p0hand=Thassa's Oracle;Demonic Consultation","p0battlefield="+lands,"p0library="+lib,"p0command=Thrasios, Triton Hero|IsCommander",
      "p1hand="+oppHand,"p1battlefield=Island;Island","p1library="+lib,"p2library="+lib,"p3library="+lib));
    st.applyToGame(g); g.getPhaseHandler().onStackResolved();
    Player me=g.getPlayers().get(0); int n=0;
    while(!g.isGameOver() && n++<60 && g.getPhaseHandler().is(PhaseType.MAIN1)) g.getPhaseHandler().mainLoopStep();
    boolean won=g.isGameOver() && g.getOutcome().getWinningLobbyPlayer()==me.getLobbyPlayer();
    System.out.println("   life "+me.getLife()+", commanders "+me.getCommanders()+", opponents "+me.getOpponents().size());
    System.out.println("   RESULT won="+won+" rejected="+rejected+" spells="+spells+" untapped lands="+me.getCardsIn(ZoneType.Battlefield).stream().filter(c->c.isLand()&&!c.isTapped()).count()+" library left="+me.getCardsIn(ZoneType.Library).size());
  }
  public static void main(String[] a){
    GuiBase.setInterface(new GuiDesktop());
    FModel.initialize(null, p->{ p.setPref(FPref.LOAD_CARD_SCRIPTS_LAZILY,true); p.setPref(FPref.UI_LANGUAGE,"en-US"); return null; });
    String three="Underground Sea;Underground Sea;Underground Sea;Underground Sea", two="Underground Sea;Underground Sea";
    List<String> A=List.of("Thassa's Oracle","+Demonic Consultation"), B=List.of("Demonic Consultation","Thassa's Oracle");
    forge.util.ThreadUtil.invokeInGameThread(() -> { try {
    run("A: Oracle, Consultation with the trigger on the stack; no interaction",three,"",A,null);
    run("B: Consultation first, then Oracle; no interaction",three,"",B,null);
    run("A into a Counterspell on Oracle",three,"Counterspell",A,"Thassa's Oracle");
    run("B into a Counterspell on Oracle",three,"Counterspell",B,"Thassa's Oracle");
    run("A with one land too few",two,"",A,null);
    } catch(Throwable t){ t.printStackTrace(System.out); } System.exit(0); });
    try{Thread.sleep(80000);}catch(InterruptedException e){}
  }
}
