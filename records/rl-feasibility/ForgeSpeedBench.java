import java.util.*; import java.util.concurrent.*; import java.util.concurrent.atomic.*; import java.nio.file.*;
import forge.*; import forge.ai.*; import forge.ai.simulation.GameCopier; import forge.deck.*; import forge.game.*; import forge.game.card.*; import forge.game.player.*; import forge.game.spellability.*; import forge.game.zone.*;
import forge.gui.GuiBase; import forge.item.PaperCard; import forge.localinstance.properties.ForgePreferences.FPref; import forge.model.FModel;
public class Bench {
  static final AtomicLong pri=new AtomicLong(), real=new AtomicLong(), acts=new AtomicLong(), optSum=new AtomicLong(), legalNs=new AtomicLong(), copyNs=new AtomicLong(), copies=new AtomicLong(), copyFail=new AtomicLong(), errs=new AtomicLong();
  static boolean randomMode, copy; static double P=0.75; static int maxTurns=Integer.getInteger("mt",16);
  static class Ctl extends PlayerControllerAi {
    final Random r; int tn=-1, n=0;
    Ctl(Game g, Player p, LobbyPlayer lp, long seed){ super(g,p,lp); r=new Random(seed); }
    @Override public List<SpellAbility> chooseSpellAbilityToPlay(){
      pri.incrementAndGet(); Player me=getPlayer(); Game g=me.getGame();
      if(!randomMode) { List<SpellAbility> l=super.chooseSpellAbilityToPlay(); if(l!=null&&!l.isEmpty()) acts.incrementAndGet(); return l; }
      int t=g.getPhaseHandler().getTurn(); if(t!=tn){tn=t;n=0;} if(n>30) return null;
      if(g.getStack().isEmpty()){ var ph=g.getPhaseHandler().getPhase(); boolean mine=g.getPhaseHandler().getPlayerTurn()==me; if(!(ph==forge.game.phase.PhaseType.UPKEEP||ph==forge.game.phase.PhaseType.END_OF_TURN||mine&&(ph==forge.game.phase.PhaseType.MAIN1||ph==forge.game.phase.PhaseType.MAIN2))) return null; }
      long s=System.nanoTime(); List<SpellAbility> o=new ArrayList<>();
      for(ZoneType z: new ZoneType[]{ZoneType.Hand,ZoneType.Command,ZoneType.Battlefield,ZoneType.Graveyard,ZoneType.Exile}) for(Card c: me.getCardsIn(z)) { try { for(SpellAbility sa: c.getAllPossibleAbilities(me,true)) { if(sa.isManaAbility()) continue; if(sa.isLandAbility() || (sa.getPayCosts()==null||!sa.getPayCosts().hasManaCost()||ComputerUtilMana.canPayManaCost(sa,me,0,false)) && ComputerUtilAbility.isFullyTargetable(sa)) o.add(sa); } } catch(RuntimeException e){ errs.incrementAndGet(); } }
      legalNs.addAndGet(System.nanoTime()-s);
      if(o.isEmpty()) return null; real.incrementAndGet(); optSum.addAndGet(o.size()+1);
      if(copy && r.nextInt(5)==0 && g.getStack().isEmpty()) { long q=System.nanoTime(); try { new GameCopier(g).makeCopy(); copyNs.addAndGet(System.nanoTime()-q); copies.incrementAndGet(); } catch(Throwable e){ copyFail.incrementAndGet(); } }
      if(r.nextDouble()>P) return null; SpellAbility sa=o.get(r.nextInt(o.size())); 
      if(sa.usesTargeting()) { sa.resetTargets(); List<GameEntity> c=new ArrayList<>(sa.getTargetRestrictions().getAllCandidates(sa,true)); Collections.shuffle(c,r); int need=Math.max(1,sa.getMinTargets()); for(GameEntity x: c) { if(need==0) break; if(sa.canTarget(x)) { sa.getTargets().add(x); need--; } } if(need>0) return null; }
      n++; acts.incrementAndGet(); return new ArrayList<>(List.of(sa)); }
    @Override public boolean mulliganKeepHand(Player f,int k){ return randomMode || super.mulliganKeepHand(f,k); }
  }
  static class Lob extends LobbyPlayerAi { final long seed; Lob(String n,long s){ super(n,null); seed=s; }
    @Override public Player createIngamePlayer(Game g,int id){ Player p=super.createIngamePlayer(g,id); p.dangerouslySetController(new Ctl(g,p,this,seed)); return p; } }
  static Deck deck(Path f) throws Exception { Deck d=new Deck(f.getFileName().toString()); DeckSection s=DeckSection.Main; for(String l: Files.readAllLines(f)){ l=l.trim(); if(l.isEmpty()||l.startsWith("#")) continue; if(l.equals("[Commander]")){s=DeckSection.Commander;continue;} if(l.equals("[Main]")){s=DeckSection.Main;continue;} int n=Integer.parseInt(l.substring(0,l.indexOf(' '))); PaperCard c=FModel.getMagicDb().getCommonCards().getCard(l.substring(l.indexOf(' ')+1)); if(c==null) throw new Exception("unknown "+l); d.getOrCreate(s).add(c,n);} return d; }
  record R(long ms,int turns,String win){}
  static R play(long seed) throws Exception {
    String[] D={"blue-farm","rog-thras","kinnan","rog-si"}; List<String> ds=new ArrayList<>(List.of(D)); Collections.shuffle(ds,new Random(seed));
    List<RegisteredPlayer> ps=new ArrayList<>(); int i=0; for(String d: ds) ps.add(RegisteredPlayer.forCommander(deck(Path.of("/mnt/project-files/rotation-1/"+d+".txt"))).setPlayer(new Lob(d,seed*7+i++)));
    GameRules r=new GameRules(GameType.Commander); r.setGamesPerMatch(1); r.setAppliedVariants(EnumSet.of(GameType.Commander)); Match m=new Match(r,ps,"b"); Game g=m.createGame();
    AtomicBoolean cut=new AtomicBoolean(); long s=System.nanoTime(); Thread w=new Thread(()->{ try { while(!g.isGameOver()){ Thread.sleep(20); if(g.getPhaseHandler().getTurn()>maxTurns || System.nanoTime()-s>150_000_000_000L){ cut.set(true); g.setGameOver(GameEndReason.Draw); return; } } } catch(InterruptedException e){} }); w.setDaemon(true); w.start();
    try { m.startGame(g); } finally { w.interrupt(); }
    System.out.println("GAME cut="+cut.get()+" turn="+g.getPhaseHandler().getTurn()+" sec="+(System.nanoTime()-s)/1000000000+" "+(cut.get()?"":g.getOutcome().getOutcomeStrings()));
    return new R((System.nanoTime()-s)/1_000_000,g.getPhaseHandler().getTurn(), g.getOutcome()==null||g.getOutcome().isDraw()?"draw/limit":g.getOutcome().getWinningLobbyPlayer().getName()+" "+String.join("|",g.getOutcome().getOutcomeStrings()).replaceAll(".*(Oracle|Consultation).*","$1")); }
  public static void main(String[] a) throws Exception { randomMode=a[0].equals("random"); int secs=Integer.parseInt(a[1]); long base=Long.parseLong(a[2]); copy=a.length>3;
    GuiBase.setInterface(new GuiDesktop()); FModel.initialize(null,p->{ p.setPref(FPref.LOAD_CARD_SCRIPTS_LAZILY,true); p.setPref(FPref.UI_LANGUAGE,"en-US"); return null; });
    java.io.PrintStream out=System.out; long[] c0=new long[3]; ExecutorService ex=Executors.newSingleThreadExecutor(q->{ Thread t=new Thread(q,"Game bench"); t.setDaemon(true); return t; });
    ex.submit(()->{ long k=base; long t0=System.nanoTime(); int warm=0; while(System.nanoTime()-t0<12e9||warm<2){ try{ play(k++);}catch(Throwable e){errs.incrementAndGet();} warm++; }
      for(AtomicLong x: new AtomicLong[]{pri,real,acts,optSum,legalNs,copyNs,copies,copyFail,errs}) x.set(0); long s=System.nanoTime(); int n=0,fail=0; long turns=0; Map<String,Integer> w=new TreeMap<>(); List<Long> ms=new ArrayList<>();
      while(System.nanoTime()-s<secs*1e9){ try{ R r=play(k++); n++; turns+=r.turns; ms.add(r.ms); w.merge(r.win.split(" ")[0],1,Integer::sum);}catch(Throwable e){ fail++; if(fail<3) e.printStackTrace(out);} }
      double el=(System.nanoTime()-s)/1e9; Collections.sort(ms);
      out.printf("RESULT %s games=%d fail=%d sec=%.1f games/min=%.1f medianMs=%d maxMs=%d turns/game=%.1f priority/game=%.0f realchoices/game=%.0f opts=%.1f actions/game=%.0f priority/s=%.0f choices/s=%.0f legalShare=%.0f%% copyMs=%.2f copies=%d copyFail=%d errs=%d wins=%s%n",a[0],n,fail,el,n*60/el,ms.isEmpty()?-1:ms.get(ms.size()/2),ms.isEmpty()?-1:ms.get(ms.size()-1),turns/(double)n,pri.get()/(double)n,real.get()/(double)n,optSum.get()/(double)Math.max(1,real.get()),acts.get()/(double)n,pri.get()/el,real.get()/el,100*legalNs.get()/1e9/el,copyNs.get()/1e6/Math.max(1,copies.get()),copies.get(),copyFail.get(),errs.get(),w); return null; }).get(); System.exit(0); }
}
