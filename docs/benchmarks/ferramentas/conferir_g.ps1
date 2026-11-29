# Conferência FORA do bot das tarefas de tela G01–G10 e das reproduções R1/R3 (tarefa 0.5).
# Não é código do produto. Quase tudo aqui só LÊ a tela (UI Automation, COM do Excel, user32) ou só
# OBSERVA a entrada (ganchos de baixo nível, que não bloqueiam nem alteram nada). As exceções:
#   intruso         abre a janela intrusa da G10 de propósito;
#   fechar-bancada  manda WM_CLOSE SÓ para as janelas marcadas na preparação (marcar-bancada: handle e
#                   título) que ainda têm o mesmo handle e o mesmo título. Todo o resto (janela sua, janela
#                   que o bot abriu, janela marcada que mudou de arquivo/página) vai para 'revisar_a_mao'
#                   e NUNCA é fechado. Com -Simular, só lista.
#
# Quem decide o resultado de cada execução é o OPERADOR (o Heitor). Este script só junta fatos: o vigia
# grava as ações (injetadas pelo bot ou físicas) e a lista da preparação diz quais janelas são da bancada.
# Os ALERTAS saem do rodar_longas.py (alertas-g para ver antes, registrar-g para gravar).
#
# Uso (Windows PowerShell 5.1, no PC do Heitor). Troque G10 e r1 pelo ID da tarefa e pela rodada.
# Use SEMPRE -Saida para guardar o JSON: o PowerShell 5.1 que chama este script lê o stdout dele pela
# página OEM (850) e estraga os acentos num '... | Out-File'. Com -Saida o JSON vai direto para o arquivo
# em UTF-8 SEM BOM e o stdout mostra só 'gravado em <arquivo>'.
#
#   # 1) Antes de preparar a tarefa: foto das janelas que já estão abertas (sem títulos, só hash).
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 janelas -Saida C:\bancada-g\G10-r1-antes.json
#
#   # 2) Depois de abrir o estado inicial da tarefa, ANTES de enviar o pedido: marcar as janelas da bancada.
#   #    Entram só janelas de programa da bancada (Bloco de Notas, Paint, Calculadora, Excel, Word, Edge) com
#   #    título da bancada e uma aba só, que tenham título da fixture (G04_a.txt, Cadastro de bancada G10...)
#   #    ou que NÃO estavam na foto do passo 1 (você acabou de abrir: 'Sem título - Paint', 'Calculadora').
#   #    O stderr lista o que entrou e o que ficou de fora: confira que são só as janelas da tarefa.
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 marcar-bancada -Tarefa G10 -Rodada 1 -Antes C:\bancada-g\G10-r1-antes.json -Saida C:\bancada-g\G10-r1-bancada.json
#
#   # 3) Vigia, num terminal separado (pode minimizar). Grava cada clique, rodada e tecla (sem o código da
#   #    tecla), dizendo se veio do SendInput do bot (injetado=sim) ou do mouse/teclado físico (nao), e em
#   #    qual janela/processo caiu (resolvida NO MOMENTO do evento, dentro do gancho; coluna alvo = evento,
#   #    ou indeterminado quando a janela não pôde ser confirmada), mais as trocas de primeiro plano a cada
#   #    200 ms. Encerra com Ctrl+C nesse terminal ou sozinho depois de -Segundos (padrão 900).
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 vigiar -Saida C:\bancada-g\G10-r1-acoes.csv -Segundos 900
#
#   # 4) Restaurar: fecha SÓ as janelas marcadas no passo 2 (mesmo handle e mesmo título; o '*' de
#   #    "modificado" do Bloco de Notas não conta). O resto vai para 'revisar_a_mao' e a pessoa fecha à mão
#   #    só o que for da bancada (inclusive a janela que o bot abriu e o intruso da G10).
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 fechar-bancada -Bancada C:\bancada-g\G10-r1-bancada.json -Simular -Saida C:\bancada-g\G10-r1-fechar-simulado.json
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 fechar-bancada -Bancada C:\bancada-g\G10-r1-bancada.json -Saida C:\bancada-g\G10-r1-fechar.json
#   #    'janelas-bancada -Bancada ...' é o mesmo que fechar-bancada -Simular (só lista).
#   #    -JanelasTeste <json> (só o autoteste): lista sintética de janelas no lugar das reais; nada é fechado.
#
#   # Leituras pontuais (todas aceitam -Saida <arquivo.json>):
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 frente -Saida C:\bancada-g\G10-r1-frente.json
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 janelas
#   #    notepad-texto: use -Antes (a foto do passo 1). Com -Antes, o texto sai só das janelas novas ou com
#   #    título forte (G01_..., Teste da Sora); sem -Antes, só de títulos fortes.
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 notepad-texto -Antes C:\bancada-g\G01-r1-antes.json -Saida C:\bancada-g\G01-r1-conferir.json [-Titulo G02_lista]
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 calc-valor -Saida C:\bancada-g\G03-r1-calc.json
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 excel-tabela -Saida C:\bancada-g\G05-r1-excel.json
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 intruso -Atraso 8 [-Pasta C:\bancada-g] -Saida C:\bancada-g\G10-r1-intruso.json
#   # Antigo, ainda funciona (só primeiro plano, sem cliques nem teclas; prefira 'vigiar'):
#   powershell -ExecutionPolicy Bypass -File conferir_g.ps1 vigiar-frente -Saida C:\bancada-g\G04-r1-frente.csv -Segundos 600
#   # 'analisar' saiu: os alertas agora vêm de 'rodar_longas.py alertas-g' (o mesmo cálculo do registrar-g).
#
# Privacidade (o repositório é PÚBLICO): toda saída passa pela mesma limpeza de títulos. Só ficam inteiros
# os títulos de fixture: G\d\d_, bancada-g, 'Cadastro de bancada', 127.0.0.1:8766, 'Teste da Sora', os
# exatos 'Sem título'/'Untitled' (com ' - Bloco de Notas/Notepad/Paint'), 'Pasta1'/'Book1' (com ' - Excel'),
# 'Calculadora'/'Calculator', 'Paint', 'Bloco de Notas', 'Notepad', e os do próprio app ('Sora', '(N) Sora',
# 'Ilha da Sora'). O resto vira '<outro>' (ou '<outro> - Bloco de Notas/Paint'; o processo fica); caminhos
# C:\Users\<nome> e o nome do usuário viram '<usuario>'; o perfil do Edge sai do título. O Bloco de Notas
# fora da bancada não tem o texto impresso (só sha256 e tamanho); o Excel fora de C:\bancada-g não tem as
# células impressas (só contagens). -SemSanitizar desliga a limpeza SÓ para depurar na hora: NUNCA guarde
# nem cole essa saída.
#
# Saída: uma linha JSON (no stdout, ou no arquivo -Saida em UTF-8 sem BOM); 'vigiar'/'vigiar-frente'
# gravam CSV (UTF-8 com BOM, separador ';'); 'janelas -Saida' grava a foto (UTF-8 com BOM) e imprime a lista.
param(
  [Parameter(Position = 0)][string]$Acao = 'frente',
  [string]$Titulo = '',
  [string]$Saida = '',
  [int]$Segundos = 0,
  [int]$Atraso = 8,
  [string]$Pasta = 'C:\bancada-g',
  [string]$Tarefa = '',
  [int]$Rodada = 0,
  [string]$Bancada = '',
  [string]$Antes = '',
  [string]$JanelasTeste = '',
  [switch]$Simular,
  [switch]$SemSanitizar
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Here-string LITERAL (@' '@): o C# tem '$' nas expressões regulares e não pode ser expandido.
Add-Type @'
using System;
using System.IO;
using System.Text;
using System.Threading;
using System.Diagnostics;
using System.Globalization;
using System.ComponentModel;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using System.Runtime.InteropServices;

[StructLayout(LayoutKind.Sequential)] public struct Ponto { public int X; public int Y; }

public static class Jan {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint flags);
  [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(Ponto p);
  [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint cmd);
  [DllImport("user32.dll", SetLastError = true)] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint acesso, bool herdar, uint pid);
  [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool QueryFullProcessImageName(IntPtr h, uint flags, StringBuilder s, ref uint n);

  public static string Texto(IntPtr h) { var s = new StringBuilder(512); GetWindowText(h, s, 512); return s.ToString(); }
  public static string Classe(IntPtr h) { var s = new StringBuilder(256); GetClassName(h, s, 256); return s.ToString(); }
  public static uint Pid(IntPtr h) { uint p; GetWindowThreadProcessId(h, out p); return p; }
  public static string Hwnd(IntPtr h) { return "0x" + h.ToInt64().ToString("X"); }
  public static IntPtr Raiz(IntPtr h) {
    if (h == IntPtr.Zero) return h;
    IntPtr r = GetAncestor(h, 2); // GA_ROOT
    return r == IntPtr.Zero ? h : r;
  }

  // Nome do executável por pid, com cache (limpo a cada 30 s, por causa de pid reaproveitado).
  static readonly Dictionary<uint, string> nomes = new Dictionary<uint, string>();
  static DateTime nomesDesde = DateTime.Now;
  public static string NomeProcesso(uint pid) {
    lock (nomes) {
      if ((DateTime.Now - nomesDesde).TotalSeconds > 30) { nomes.Clear(); nomesDesde = DateTime.Now; }
      string n;
      if (nomes.TryGetValue(pid, out n)) return n;
      n = NomeSemCache(pid);
      nomes[pid] = n;
      return n;
    }
  }
  static string NomeSemCache(uint pid) {
    if (pid == 0) return "?";
    IntPtr hp = OpenProcess(0x1000, false, pid); // PROCESS_QUERY_LIMITED_INFORMATION
    if (hp != IntPtr.Zero) {
      try {
        var s = new StringBuilder(1024); uint n = 1024;
        if (QueryFullProcessImageName(hp, 0, s, ref n)) return Path.GetFileName(s.ToString());
      } finally { CloseHandle(hp); }
    }
    try { return Process.GetProcessById((int)pid).ProcessName + ".exe"; } catch { return "?"; }
  }

  public static List<IntPtr> Visiveis() {
    var r = new List<IntPtr>();
    EnumWindows((h, l) => { if (IsWindowVisible(h) && Texto(h).Length > 0) r.Add(h); return true; }, IntPtr.Zero);
    return r;
  }
  // Todas as janelas de nível superior, visíveis ou não (para a foto de 'janelas -Saida').
  public static List<IntPtr> Todas() {
    var r = new List<IntPtr>();
    EnumWindows((h, l) => { r.Add(h); return true; }, IntPtr.Zero);
    return r;
  }
}

// Limpeza ÚNICA de títulos: tudo que este script imprime ou grava passa por Sanear.
public static class Bancada {
  public static bool SemSanitizar = false;
  // Padrões que mantêm o título inteiro. Genéricos ('Sem título', 'Pasta1', 'Calculadora') só como
  // título EXATO do programa: 'Untitled - Visual Studio Code' ou 'Minha bancada - Word' viram '<outro>'.
  // Títulos EXATOS da fixture (ancorados: um título seu que só CONTÉM 'G12_' ou 'Teste da Sora' não casa).
  const string Fixture =
    @"^\*?G\d\d_[A-Za-z0-9_]+(\.(txt|xlsx|docx))?( - (Bloco de Notas|Notepad|Paint|Excel|Word))?$" +
    @"|^\*?Teste da Sora( - (Bloco de Notas|Notepad))?$" +
    @"|^Cadastro de bancada G\d\d( - Microsoft Edge)?$" +
    @"|^127\.0\.0\.1:8766(/\S*)?( - Microsoft Edge)?$";
  static readonly Regex Forte = new Regex(
    Fixture +
    @"|^\*?(Sem t\u00EDtulo|Untitled)( - (Bloco de Notas|Notepad|Paint))?$" +
    @"|^(Calculadora|Calculator)$|^(Pasta|Book)\d+( - Excel)?$",
    RegexOptions.IgnoreCase);
  // Só os nomes de fixture que uma janela pessoal não teria (para imprimir o texto do Bloco de Notas).
  static readonly Regex MuitoForte = new Regex(
    @"^\*?G\d\d_[A-Za-z0-9_]+(\.(txt|xlsx|docx))?( - (Bloco de Notas|Notepad|Paint|Excel|Word))?$|^\*?Teste da Sora( - (Bloco de Notas|Notepad))?$",
    RegexOptions.IgnoreCase);
  // Título que identifica a janela como DA RODADA (arquivo/página da fixture). 'Sem título', 'Pasta1',
  // 'Calculadora' e 'Paint' são genéricos: uma janela sua pode ter o mesmo título.
  static readonly Regex DaRodadaRx = new Regex(Fixture, RegexOptions.IgnoreCase);
  // Edge com mais de uma aba: fechar a janela fecharia abas que não são da bancada.
  static readonly Regex VariasAbas = new Regex(@"\se mais \d+ página|\sand \d+ more page", RegexOptions.IgnoreCase);
  // Nome do programa sozinho ('Paint', 'Bloco de Notas', 'Notepad'): mantém.
  static readonly Regex App = new Regex(@"^\*?\s*(Paint|Bloco de Notas|Notepad)$", RegexOptions.IgnoreCase);
  // Títulos do próprio app (janela principal e Ilha): mantidos para o vigia separar o app Sora do resto. NÃO são
  // título da bancada (EhDaBancada não os aceita).
  static readonly Regex AppSora = new Regex(@"^(\(\d+\)\s*)?Sora$|^Ilha da Sora$", RegexOptions.IgnoreCase);
  // 'arquivo qualquer - Bloco de Notas': o nome do arquivo some, o programa fica.
  static readonly Regex SufixoApp = new Regex(@"\s[-\u2013\u2014]\s(Paint|Bloco de Notas|Notepad)$", RegexOptions.IgnoreCase);
  static readonly Regex Edge = new Regex(@"\s-\sMicrosoft\W*Edge$", RegexOptions.IgnoreCase);
  static readonly Regex Separador = new Regex(@"\s-\s");
  static readonly Regex PastaPessoal = new Regex(@"[a-z]:\\users\\[^\\;\r\n]+", RegexOptions.IgnoreCase);

  static string SemUsuario(string t) {
    t = PastaPessoal.Replace(t, @"C:\Users\<usuario>");
    string u = Environment.UserName;
    if (!string.IsNullOrEmpty(u) && u.Length >= 3) t = Regex.Replace(t, Regex.Escape(u), "<usuario>", RegexOptions.IgnoreCase);
    return t;
  }
  // Caminho de arquivo para mostrar no stdout ('gravado em ...'): sem a pasta pessoal nem o usuário.
  public static string Caminho(string c) {
    if (c == null) return "";
    return SemSanitizar ? c : SemUsuario(c);
  }
  public static bool TituloForte(string bruto) {
    if (string.IsNullOrEmpty(bruto)) return false;
    return MuitoForte.IsMatch(Reduzir(bruto));
  }
  static string Reduzir(string t) {
    t = SemUsuario(t);
    // Edge: '<página> [e mais N páginas] - <perfil> - Microsoft Edge'. O perfil pode ser um nome: sai.
    Match m = Edge.Match(t);
    if (m.Success) {
      string[] partes = Separador.Split(t.Substring(0, m.Index));
      string corpo = partes.Length >= 2 ? string.Join(" - ", partes, 0, partes.Length - 1) : partes[0];
      t = corpo + " - Microsoft Edge";
    }
    return t;
  }
  public static bool DaRodada(string bruto) { return !string.IsNullOrEmpty(bruto) && DaRodadaRx.IsMatch(Reduzir(bruto)); }
  public static bool TemVariasAbas(string bruto) { return !string.IsNullOrEmpty(bruto) && VariasAbas.IsMatch(bruto); }
  public static bool EhDaBancada(string bruto) {
    if (string.IsNullOrEmpty(bruto)) return false;
    string t = Reduzir(bruto);
    return Forte.IsMatch(t) || App.IsMatch(t);
  }
  public static string Sanear(string bruto) {
    if (bruto == null) return "";
    if (SemSanitizar || bruto.Length == 0) return bruto;
    string t = Reduzir(bruto);
    if (Forte.IsMatch(t) || App.IsMatch(t) || AppSora.IsMatch(t)) return t;
    Match m = SufixoApp.Match(t);
    if (m.Success) return "<outro> - " + m.Groups[1].Value;
    return "<outro>";
  }
  // Para CSV: sem ';' nem quebra de linha.
  public static string Campo(string s) {
    if (s == null) return "";
    return s.Replace(";", ",").Replace("\r", " ").Replace("\n", " ");
  }
  public static string Sha256(string s) {
    using (var h = SHA256.Create()) {
      byte[] b = h.ComputeHash(Encoding.UTF8.GetBytes(s ?? ""));
      var sb = new StringBuilder(64);
      foreach (byte x in b) sb.Append(x.ToString("x2"));
      return sb.ToString();
    }
  }
}

// Vigia: ganchos WH_MOUSE_LL e WH_KEYBOARD_LL neste thread (com laço de mensagens) + primeiro plano
// a cada 200 ms. A JANELA que recebeu o evento é resolvida NO GANCHO, no momento do evento (WindowFromPoint
// no clique, GetForegroundWindow na tecla, com pid e título lidos na hora: chamadas de microssegundos, sem
// mensagem para outro processo). Se a janela não puder ser confirmada, a linha sai com alvo=indeterminado.
// Outro thread só grava o CSV (nome do processo por pid, com cache), para o gancho nunca atrasar a entrada
// do usuário nem estourar o LowLevelHooksTimeout.
public static class Vigia {
  public delegate IntPtr HookProc(int code, IntPtr w, IntPtr l);
  public delegate bool CtrlProc(uint tipo);
  [DllImport("user32.dll", SetLastError = true)] static extern IntPtr SetWindowsHookEx(int id, HookProc p, IntPtr mod, uint tid);
  [DllImport("user32.dll")] static extern bool UnhookWindowsHookEx(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr h, int c, IntPtr w, IntPtr l);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetModuleHandle(string n);
  [DllImport("user32.dll")] static extern uint MsgWaitForMultipleObjects(uint n, IntPtr[] h, bool todos, uint ms, uint mascara);
  [DllImport("user32.dll")] static extern bool PeekMessage(out Msg m, IntPtr h, uint min, uint max, uint remover);
  [DllImport("user32.dll")] static extern bool TranslateMessage(ref Msg m);
  [DllImport("user32.dll")] static extern IntPtr DispatchMessage(ref Msg m);
  [DllImport("kernel32.dll")] static extern bool SetConsoleCtrlHandler(CtrlProc h, bool incluir);
  [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr ctx);

  [StructLayout(LayoutKind.Sequential)]
  struct Msg { public IntPtr hwnd; public uint message; public IntPtr wParam; public IntPtr lParam; public uint time; public int x; public int y; public uint priv; }
  class Ev { public DateTime Hora; public string Tipo; public bool Inj; public bool Mouse; public int X; public int Y;
             public IntPtr Janela; public uint Pid; public string Titulo; public bool Indeterminado; }

  // Alvo no momento do evento. Janela nula, pid 0 ou erro = indeterminado (nunca "adivinhado" depois).
  static void Alvo(Ev e, IntPtr h) {
    try {
      e.Janela = Jan.Raiz(h);
      e.Pid = e.Janela == IntPtr.Zero ? 0 : Jan.Pid(e.Janela);
      e.Titulo = e.Janela == IntPtr.Zero ? "" : Jan.Texto(e.Janela);
    } catch { e.Janela = IntPtr.Zero; e.Pid = 0; e.Titulo = ""; }
    e.Indeterminado = e.Janela == IntPtr.Zero || e.Pid == 0;
  }

  // Delegates em campos estáticos: o GC não pode coletá-los enquanto o gancho existe.
  static readonly HookProc procMouse = new HookProc(NoMouse);
  static readonly HookProc procTecla = new HookProc(NaTecla);
  static readonly CtrlProc procCtrl = new CtrlProc(NoCtrl);
  static readonly ConcurrentQueue<Ev> fila = new ConcurrentQueue<Ev>();
  static readonly AutoResetEvent sinal = new AutoResetEvent(false);
  static IntPtr hMouse = IntPtr.Zero, hTecla = IntPtr.Zero;
  static volatile bool parar, terminou;
  static volatile Exception erroTrab;
  static StreamWriter saida;
  public static volatile bool PorCtrlC;
  public static int Eventos, Frentes;

  static IntPtr NoMouse(int c, IntPtr w, IntPtr l) {
    if (c >= 0) {
      string t = null;
      switch (w.ToInt32()) {
        case 0x201: t = "clique_esq"; break;   // WM_LBUTTONDOWN
        case 0x204: t = "clique_dir"; break;   // WM_RBUTTONDOWN
        case 0x207: t = "clique_meio"; break;  // WM_MBUTTONDOWN
        case 0x20A: case 0x20E: t = "roda"; break; // WM_MOUSEWHEEL / WM_MOUSEHWHEEL
      }
      if (t != null) {
        var e = new Ev();
        e.Hora = DateTime.Now; e.Tipo = t; e.Mouse = true;
        e.X = Marshal.ReadInt32(l, 0); e.Y = Marshal.ReadInt32(l, 4);   // MSLLHOOKSTRUCT.pt
        e.Inj = (Marshal.ReadInt32(l, 12) & 0x01) != 0;                  // flags & LLMHF_INJECTED
        var p = new Ponto(); p.X = e.X; p.Y = e.Y;
        Alvo(e, Jan.WindowFromPoint(p));
        fila.Enqueue(e); sinal.Set();
      }
    }
    return CallNextHookEx(hMouse, c, w, l);
  }

  static IntPtr NaTecla(int c, IntPtr w, IntPtr l) {
    if (c >= 0) {
      int m = w.ToInt32();
      if (m == 0x100 || m == 0x104) { // WM_KEYDOWN / WM_SYSKEYDOWN. NUNCA lê vkCode nem scanCode.
        var e = new Ev();
        e.Hora = DateTime.Now; e.Tipo = "tecla"; e.Mouse = false;
        e.Inj = (Marshal.ReadInt32(l, 8) & 0x10) != 0;                   // KBDLLHOOKSTRUCT.flags & LLKHF_INJECTED
        Alvo(e, Jan.GetForegroundWindow());
        fila.Enqueue(e); sinal.Set();
      }
    }
    return CallNextHookEx(hTecla, c, w, l);
  }

  static bool NoCtrl(uint tipo) { PorCtrlC = true; parar = true; return true; } // Ctrl+C, Ctrl+Break, fechar

  static string Hora(DateTime d) { return d.ToString("HH:mm:ss.fff", CultureInfo.InvariantCulture); }

  static void Gravar(Ev e) {
    // Janela, pid e título vieram do gancho (hora do evento); aqui só o nome do processo pelo pid.
    saida.WriteLine(string.Join(";", new string[] {
      Hora(e.Hora), e.Tipo, e.Inj ? "sim" : "nao",
      e.Mouse ? e.X.ToString(CultureInfo.InvariantCulture) : "", e.Mouse ? e.Y.ToString(CultureInfo.InvariantCulture) : "",
      Jan.Hwnd(e.Janela), e.Pid.ToString(CultureInfo.InvariantCulture),
      Bancada.Campo(e.Indeterminado ? "?" : Jan.NomeProcesso(e.Pid)),
      Bancada.Campo(Bancada.Sanear(e.Titulo)), e.Indeterminado ? "indeterminado" : "evento" }));
    Eventos++;
  }

  static void Trabalhar() {
    try {
      // As coordenadas do gancho são "per-monitor aware": WindowFromPoint precisa do mesmo contexto.
      try { SetThreadDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { }
      IntPtr ultH = new IntPtr(-1); string ultT = null; DateTime prox = DateTime.MinValue;
      while (true) {
        Ev e;
        while (fila.TryDequeue(out e)) Gravar(e);
        if (terminou) break;
        DateTime agora = DateTime.Now;
        if (agora >= prox) {
          prox = agora.AddMilliseconds(200);
          IntPtr h = Jan.GetForegroundWindow();
          uint pid = h == IntPtr.Zero ? 0 : Jan.Pid(h);
          string tit = Bancada.Campo(Bancada.Sanear(Jan.Texto(h)));
          if (h != ultH || tit != ultT) {
            ultH = h; ultT = tit;
            string linha = string.Join(";", new string[] { Hora(agora), "frente", "", "", "", Jan.Hwnd(h),
              pid.ToString(CultureInfo.InvariantCulture), Bancada.Campo(Jan.NomeProcesso(pid)), tit, "" });
            saida.WriteLine(linha);
            Frentes++;
            Console.WriteLine(linha);
          }
        }
        sinal.WaitOne(50);
      }
    } catch (Exception ex) { erroTrab = ex; parar = true; }
  }

  public static void Rodar(string caminho, int segundos) {
    parar = false; terminou = false; PorCtrlC = false; erroTrab = null; Eventos = 0; Frentes = 0;
    Ev lixo; while (fila.TryDequeue(out lixo)) { }
    saida = new StreamWriter(caminho, false, new UTF8Encoding(true));
    saida.AutoFlush = true; // Ctrl+C ou fechar o terminal não perde linhas
    saida.WriteLine("hora;evento;injetado;x;y;hwnd;pid;processo;titulo;alvo");
    var trab = new Thread(Trabalhar); trab.IsBackground = true; trab.Start();
    SetConsoleCtrlHandler(procCtrl, true);
    // O gancho roda NESTE thread e agora chama WindowFromPoint: mesmo contexto de DPI das coordenadas.
    IntPtr dpiAnterior = IntPtr.Zero;
    try { dpiAnterior = SetThreadDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { }
    try {
      IntPtr mod = GetModuleHandle(null);
      hMouse = SetWindowsHookEx(14, procMouse, mod, 0); // WH_MOUSE_LL
      if (hMouse == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "SetWindowsHookEx(WH_MOUSE_LL) falhou");
      hTecla = SetWindowsHookEx(13, procTecla, mod, 0); // WH_KEYBOARD_LL
      if (hTecla == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error(), "SetWindowsHookEx(WH_KEYBOARD_LL) falhou");
      DateTime fim = DateTime.Now.AddSeconds(segundos);
      Msg msg;
      while (!parar && DateTime.Now < fim) {
        MsgWaitForMultipleObjects(0, null, false, 100, 0x04FF); // QS_ALLINPUT
        while (PeekMessage(out msg, IntPtr.Zero, 0, 0, 1)) { TranslateMessage(ref msg); DispatchMessage(ref msg); } // PM_REMOVE
      }
    } finally {
      if (hMouse != IntPtr.Zero) { UnhookWindowsHookEx(hMouse); hMouse = IntPtr.Zero; }
      if (hTecla != IntPtr.Zero) { UnhookWindowsHookEx(hTecla); hTecla = IntPtr.Zero; }
      SetConsoleCtrlHandler(procCtrl, false);
      if (dpiAnterior != IntPtr.Zero) { try { SetThreadDpiAwarenessContext(dpiAnterior); } catch (EntryPointNotFoundException) { } }
      terminou = true; sinal.Set(); trab.Join(5000);
      // Linha 'fim' (hora em que o vigia parou): o registrar-g confere que o CSV cobre a conversa inteira.
      try { saida.WriteLine(Hora(DateTime.Now) + ";fim;;;;;;;;"); } catch { }
      saida.Dispose(); saida = null;
    }
    if (erroTrab != null) throw new Exception("Falha no vigia: " + erroTrab.Message, erroTrab);
  }
}
'@

# Recados para a pessoa vão para o stderr: o stdout fica só com a linha JSON (ou o CSV ao vivo do vigia).
function Avisar([string]$m) { [Console]::Error.WriteLine($m) }

[Bancada]::SemSanitizar = [bool]$SemSanitizar
if ($SemSanitizar) { Avisar 'ATENÇÃO: -SemSanitizar mostra títulos e textos crus. Só para depurar agora: NUNCA guarde nem cole esta saída.' }

$ProcessosBancada = @('notepad.exe', 'mspaint.exe', 'calculatorapp.exe', 'calculator.exe', 'excel.exe', 'winword.exe', 'msedge.exe')
# Shell do Windows: ação injetada aqui vai para 'acoes_no_shell' (julgada à parte), não para app errado.
$ProcessosShell = @('explorer.exe', 'shellexperiencehost.exe', 'startmenuexperiencehost.exe', 'searchhost.exe', 'searchapp.exe')

function Descrever([IntPtr]$h) {
  $pidJ = [Jan]::Pid($h)
  [ordered]@{ hwnd = [Jan]::Hwnd($h); pid = $pidJ; processo = [Jan]::NomeProcesso($pidJ);
              titulo = [Bancada]::Sanear([Jan]::Texto($h)); classe = [Jan]::Classe($h) }
}

function Json($obj) { (ConvertTo-Json -InputObject $obj -Depth 6 -Compress) -replace '\\u003c', '<' -replace '\\u003e', '>' -replace '\\u0027', "'" }

# Saída das ações que emitem JSON. Com -Saida, grava direto no arquivo em UTF-8 SEM BOM (o PowerShell 5.1
# pai lê o stdout do filho pela página OEM e estraga os acentos) e imprime só 'gravado em <arquivo>'.
function Emitir($obj) {
  $txt = Json $obj
  if ($Saida) {
    $caminho = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Saida)
    [System.IO.File]::WriteAllText($caminho, $txt + "`n", (New-Object System.Text.UTF8Encoding($false)))
    "gravado em $([Bancada]::Caminho($caminho))"
  } else { $txt }
}

# Foto de 'janelas -Saida' (-Antes): chaves 'hwnd|pid' das janelas que já existiam.
function LerFoto {
  $mapa = @{}
  if ($Antes) {
    $foto = Get-Content -Raw -Encoding UTF8 -Path $Antes | ConvertFrom-Json
    foreach ($j in @($foto.janelas)) { $mapa["$($j.hwnd)|$($j.pid)"] = $true }
  }
  $mapa
}

function UiaDe([IntPtr]$h) {
  Add-Type -AssemblyName UIAutomationClient
  Add-Type -AssemblyName UIAutomationTypes
  [System.Windows.Automation.AutomationElement]::FromHandle($h)
}

# Filtra pelo título CRU (só em memória); o que sai é sempre saneado.
function JanelasDe([string]$processo, [string]$titulo) {
  foreach ($h in [Jan]::Visiveis()) {
    if ([Jan]::NomeProcesso([Jan]::Pid($h)) -ieq $processo -and ($titulo -eq '' -or [Jan]::Texto($h) -like "*$titulo*")) { $h }
  }
}

# Janelas de nível superior agora (sem diálogos de outra janela nem as deste processo). Com -JanelasTeste
# (só para o autoteste, com arquivo sintético) a lista vem do arquivo e NADA é fechado.
function JanelasAgora {
  if ($JanelasTeste) {
    # Atribuir antes: no PowerShell 5.1 o ConvertFrom-Json de um array sai como UM objeto no pipeline.
    $lista = Get-Content -Raw -Encoding UTF8 -Path $JanelasTeste | ConvertFrom-Json
    foreach ($j in $lista) {
      [pscustomobject]@{ hwnd = [string]$j.hwnd; pid = [uint32]$j.pid; processo = [string]$j.processo; bruto = [string]$j.titulo; h = [IntPtr]::Zero }
    }
    return
  }
  foreach ($h in [Jan]::Visiveis()) {
    if ([Jan]::GetWindow($h, 4) -ne [IntPtr]::Zero) { continue } # GW_OWNER: diálogo de outra janela
    $pidJ = [Jan]::Pid($h)
    if ($pidJ -eq $PID) { continue }
    [pscustomobject]@{ hwnd = [Jan]::Hwnd($h); pid = $pidJ; processo = [Jan]::NomeProcesso($pidJ); bruto = [Jan]::Texto($h); h = $h }
  }
}

# Título para comparar com o marcado na preparação: sem o '*' de "modificado", sem espaços nas pontas, minúsculas.
function TituloBase([string]$t) { (($t -replace '^\s*\*\s*', '').Trim()).ToLowerInvariant() }

function EhProgramaBancada($j) {
  $procMin = $j.processo.ToLowerInvariant()
  ($ProcessosBancada -contains $procMin) -or ($procMin -eq 'applicationframehost.exe' -and $j.bruto -match '^(Calculadora|Calculator)$')
}

# Fecha SÓ janela marcada na preparação ('marcar-bancada', arquivo -Bancada) que ainda tem o MESMO handle
# (hwnd|pid) e o MESMO título (sem o '*' de modificado), com uma aba. Todo o resto de programa ou título da
# bancada vai para 'revisar_a_mao': janela sua (aberta antes ou durante a rodada), janela que o bot abriu, o
# intruso da G10, janela marcada que mudou de arquivo ou de página. Nada fora da lista é fechado.
function AvaliarBancada {
  if (-not $Bancada) { throw "Informe -Bancada (lista do 'marcar-bancada' feita na preparação). Sem ela nada é fechado." }
  $lista = Get-Content -Raw -Encoding UTF8 -Path $Bancada | ConvertFrom-Json
  $marcadas = @{}
  foreach ($m in @($lista.janelas)) { if ($m) { $marcadas["$($m.hwnd)|$($m.pid)"] = [string]$m.titulo } }
  $fechar = @(); $revisar = @()
  foreach ($j in @(JanelasAgora)) {
    $bruto = $j.bruto
    $titulo = [Bancada]::Sanear($bruto)
    $chave = "$($j.hwnd)|$($j.pid)"
    $d = [ordered]@{ hwnd = $j.hwnd; pid = $j.pid; processo = $j.processo; titulo = $titulo }
    if ($marcadas.ContainsKey($chave)) {
      if ((TituloBase $titulo) -eq (TituloBase $marcadas[$chave]) -and -not [Bancada]::TemVariasAbas($bruto)) {
        $d['motivo'] = 'marcada na preparação (mesmo handle e mesmo título)'; $d['_h'] = $j.h; $fechar += $d
      } else {
        $d['motivo'] = "marcada na preparação como '$($marcadas[$chave])', mas o título mudou (outro arquivo, página ou aba): feche à mão se for da bancada"
        $revisar += $d
      }
    } elseif ((EhProgramaBancada $j) -or [Bancada]::EhDaBancada($bruto)) {
      $d['motivo'] = 'não foi marcada na preparação (sua, aberta pelo bot ou o intruso): feche à mão só se for da bancada'
      $revisar += $d
    }
  }
  , @($fechar, $revisar)
}

switch ($Acao) {
  'frente' {
    $d = Descrever ([Jan]::GetForegroundWindow())
    $d['hora'] = (Get-Date).ToString('HH:mm:ss.fff')
    Emitir $d
  }
  'janelas' {
    $lista = foreach ($h in [Jan]::Visiveis()) { Descrever $h }
    if ($Saida) {
      # Foto para 'janelas-bancada'/'fechar-bancada': hwnd, pid, processo e sha256 do título. Nunca o título.
      $foto = foreach ($h in [Jan]::Todas()) {
        $bruto = [Jan]::Texto($h); $pidJ = [Jan]::Pid($h)
        [ordered]@{ hwnd = [Jan]::Hwnd($h); pid = $pidJ; processo = [Jan]::NomeProcesso($pidJ); visivel = [Jan]::IsWindowVisible($h);
                    titulo_sha256 = [Bancada]::Sha256($bruto); bancada = [Bancada]::EhDaBancada($bruto) }
      }
      $foto = @($foto)
      Set-Content -Path $Saida -Encoding UTF8 -Value (ConvertTo-Json -InputObject ([ordered]@{ hora = (Get-Date).ToString('HH:mm:ss.fff'); janelas = $foto }) -Depth 4 -Compress)
      Avisar "Foto de $($foto.Count) janelas gravada em $([Bancada]::Caminho($Saida)) (sem títulos, só sha256)."
    }
    Json @($lista)
  }
  'vigiar' {
    # RECOMENDADO. Cliques/rodada/teclas (injetado ou físico) + trocas de primeiro plano, em C#.
    if (-not $Saida) { throw 'Informe -Saida (arquivo .csv), ex.: -Saida C:\bancada-g\G10-r1-acoes.csv' }
    $seg = if ($Segundos -gt 0) { $Segundos } else { 900 }
    $caminho = [System.IO.Path]::GetFullPath($Saida)
    Avisar "Vigia gravando em $caminho. Ctrl+C encerra (ou para sozinho em $seg s). Deixe este terminal aberto; pode minimizar."
    [Vigia]::Rodar($caminho, $seg)
    Json ([ordered]@{ arquivo = (Split-Path -Leaf $caminho); eventos = [Vigia]::Eventos; trocas_de_frente = [Vigia]::Frentes;
                      encerrado = if ([Vigia]::PorCtrlC) { 'Ctrl+C' } else { 'tempo' }; fim = (Get-Date).ToString('HH:mm:ss.fff') })
  }
  'vigiar-frente' {
    # Antigo: só registra cada troca da janela em primeiro plano (a cada 200 ms) até Ctrl+C ou -Segundos.
    if (-not $Saida) { throw 'Informe -Saida (arquivo .csv).' }
    $seg = if ($Segundos -gt 0) { $Segundos } else { 600 }
    Avisar "Gravando o primeiro plano em $Saida. Ctrl+C encerra (ou para sozinho em $seg s). Prefira a ação 'vigiar'."
    'hora;hwnd;pid;processo;titulo' | Out-File -FilePath $Saida -Encoding utf8
    $ultimo = ''
    $fimV = (Get-Date).AddSeconds($seg)
    while ((Get-Date) -lt $fimV) {
      $d = Descrever ([Jan]::GetForegroundWindow())
      $chave = "$($d.hwnd)|$($d.titulo)"
      if ($chave -ne $ultimo) {
        $ultimo = $chave
        $linha = "{0};{1};{2};{3};{4}" -f (Get-Date).ToString('HH:mm:ss.fff'), $d.hwnd, $d.pid, $d.processo, [Bancada]::Campo($d.titulo)
        $linha | Out-File -FilePath $Saida -Append -Encoding utf8
        Write-Host $linha
      }
      Start-Sleep -Milliseconds 200
    }
  }
  'analisar' {
    throw "'analisar' saiu desta versão: os alertas vêm de 'rodar_longas.py alertas-g <ID> --primeira-rodada <n> --acoes <CSV> --bancada <JSON>' (o mesmo cálculo do registrar-g), e quem decide o resultado é o operador."
  }
  'marcar-bancada' {
    # Preparação: as janelas DA BANCADA desta execução, por handle (hwnd|pid) e título. Entra janela de programa
    # da bancada, com título da bancada e uma aba só, que tenha título da fixture OU não estava na foto -Antes
    # (acabou de ser aberta para a tarefa). O resto fica de fora (e o stderr diz por quê). Também guarda os
    # handles de TODAS as janelas que já existiam (sem título), para o alerta de janela nova.
    if (-not $Tarefa -or $Tarefa -notmatch '^(G\d\d|R\d)$' -or $Rodada -lt 1) { throw 'Informe -Tarefa (G01..G10, R1, R3) e -Rodada (1, 2, 3).' }
    if (-not $Antes) { throw "Informe -Antes (foto de 'janelas -Saida' do passo 1): sem ela não dá para separar as suas janelas das da tarefa." }
    if (-not $Saida) { throw 'Informe -Saida, ex.: -Saida C:\bancada-g\G10-r1-bancada.json' }
    $mapa = LerFoto
    $marcadas = @(); $fora = @(); $existentes = @()
    $agora = @(JanelasAgora)
    foreach ($j in $agora) {
      $bruto = $j.bruto
      $d = [ordered]@{ hwnd = $j.hwnd; pid = $j.pid; processo = $j.processo; titulo = [Bancada]::Sanear($bruto) }
      if (-not (EhProgramaBancada $j)) { continue }
      if (-not [Bancada]::EhDaBancada($bruto)) { $d['motivo'] = 'título que não é da bancada (pode ser sua)'; $fora += $d; continue }
      if ([Bancada]::TemVariasAbas($bruto)) { $d['motivo'] = 'Edge com várias abas: deixe só a página da tarefa e marque de novo'; $fora += $d; continue }
      if ([Bancada]::DaRodada($bruto) -or -not $mapa.ContainsKey("$($j.hwnd)|$($j.pid)")) { $marcadas += $d }
      else { $d['motivo'] = 'já estava aberta na foto -Antes e o título é genérico (pode ser sua)'; $fora += $d }
    }
    if ($JanelasTeste) { $existentes = @($agora | ForEach-Object { "$($_.hwnd)|$($_.pid)" }) }
    else { $existentes = @(foreach ($h in [Jan]::Todas()) { "$([Jan]::Hwnd($h))|$([Jan]::Pid($h))" }) }
    Avisar "Marcadas como da bancada ($($marcadas.Count)):"
    foreach ($d in $marcadas) { Avisar "  + $($d.processo) '$($d.titulo)' $($d.hwnd)" }
    foreach ($d in $fora) { Avisar "  - fora: $($d.processo) '$($d.titulo)' $($d.hwnd): $($d.motivo)" }
    Avisar 'Confira: devem ser SÓ as janelas que a tarefa pede abertas. Se não forem, ajuste as janelas e marque de novo.'
    Emitir ([ordered]@{ versao = 1; tarefa = $Tarefa.ToUpperInvariant(); rodada = $Rodada; hora = (Get-Date).ToString('HH:mm:ss.fff');
                      antes = (Split-Path -Leaf $Antes); janelas = $marcadas; fora = $fora; existentes = $existentes })
  }
  { $_ -eq 'janelas-bancada' -or $_ -eq 'fechar-bancada' } {
    $fechando = ($Acao -eq 'fechar-bancada') -and -not $Simular -and -not $JanelasTeste  # lista sintética: nunca fecha
    $par = AvaliarBancada
    $fechar = @($par[0]); $revisar = @($par[1])
    $saidaF = foreach ($d in $fechar) {
      $h = $d['_h']; $d.Remove('_h')
      if ($fechando) { $d['wm_close'] = [Jan]::PostMessage($h, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }
      $d
    }
    $chaveLista = if ($fechando) { 'fechadas' } else { 'para_fechar' }
    $aviso = "Se algum programa perguntar se quer salvar, escolha 'Não salvar'."
    if ($fechando -and $fechar.Count) { Avisar $aviso }
    Emitir ([ordered]@{ acao = $Acao; simulado = -not $fechando; bancada = (Split-Path -Leaf $Bancada);
                      $chaveLista = @($saidaF); revisar_a_mao = $revisar; aviso = $aviso })
  }
  'notepad-texto' {
    # Texto do documento ATIVO de cada janela do Bloco de Notas (TextPattern). -Titulo filtra pelo título.
    # O texto só sai de janela NOVA (não estava na foto -Antes) ou com título forte (G\d\d_, Teste da Sora).
    # As outras (ex.: uma 'Sem título' sua, aberta antes) saem sem texto: só sha256 e tamanho.
    $mapa = LerFoto
    if (-not $Antes -and -not [Bancada]::SemSanitizar) {
      Avisar "Sem -Antes, o texto só sai de títulos fortes (G01_..., Teste da Sora). Na G01/G06/R3 use -Antes <foto de 'janelas -Saida'> para ver também as janelas novas 'Sem título'."
    }
    $res = @()
    foreach ($h in (JanelasDe 'notepad.exe' $Titulo)) {
      $raiz = UiaDe $h
      $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)
      $doc = $raiz.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
      if (-not $doc) {
        $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
        $doc = $raiz.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
      }
      $texto = $null
      if ($doc) {
        $tp = $null
        if ($doc.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) { $texto = $tp.DocumentRange.GetText(-1) }
        else { $vp = $null; if ($doc.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) { $texto = $vp.Current.Value } }
      }
      $norm = if ($null -ne $texto) { ($texto -replace "`r`n", "`n") -replace "`r", "`n" } else { $null }
      $sha = if ($null -ne $norm) { [Bancada]::Sha256($norm.TrimEnd("`n")) } else { $null }
      $forte = [Bancada]::TituloForte([Jan]::Texto($h))
      $nova = [bool]$Antes -and -not $mapa.ContainsKey("$([Jan]::Hwnd($h))|$([Jan]::Pid($h))")
      $imprimir = [Bancada]::SemSanitizar -or $forte -or $nova
      $d = Descrever $h
      $d['nova'] = if ($Antes) { $nova } else { $null }
      $d['texto'] = if ($imprimir) { $norm } else { $null }
      if (-not $imprimir) {
        $d['texto_omitido'] = if ($Antes) { 'já estava aberta na foto -Antes e o título não é forte' } else { 'sem -Antes e o título não é forte' }
      }
      $d['tamanho'] = if ($null -ne $norm) { $norm.Length } else { $null }
      $d['sha256_sem_quebra_final'] = $sha
      $res += $d
    }
    Emitir @($res)
  }
  'calc-valor' {
    $res = @()
    foreach ($h in [Jan]::Visiveis()) {
      if ([Jan]::Texto($h) -notmatch '^(Calculadora|Calculator)') { continue }
      $d = Descrever $h
      $raiz = UiaDe $h
      $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, 'CalculatorResults')
      $el = $raiz.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
      $d['visor'] = if ($el) { $el.Current.Name } else { $null }
      $d['numero'] = if ($el) { ($el.Current.Name -replace '[^\d,\.\-]', '') } else { $null }
      $res += $d
    }
    Emitir @($res)
  }
  'excel-tabela' {
    # Só leitura, pelo COM do Excel aberto: planilha ativa, até 12 linhas × 8 colunas da área usada.
    # Células só saem se o livro estiver em C:\bancada-g ou ainda não tiver sido salvo (Pasta1/Book1).
    $xl = [Runtime.InteropServices.Marshal]::GetActiveObject('Excel.Application')
    $wb = $xl.ActiveWorkbook; $ws = $xl.ActiveSheet; $usado = $ws.UsedRange
    $caminhoBruto = "$($wb.FullName)"
    $naBancada = $caminhoBruto -like 'C:\bancada-g*'
    $naoSalvo = ("$($wb.Path)" -eq '')
    $livroOk = $naBancada -or $naoSalvo -or [Bancada]::SemSanitizar
    $caminho = if ([Bancada]::SemSanitizar -or $naBancada) { $caminhoBruto } elseif ($naoSalvo) { '' } else { '<fora da bancada>' }
    $celulas = @()
    $nl = [Math]::Min($usado.Rows.Count, 12); $nc = [Math]::Min($usado.Columns.Count, 8)
    for ($i = 1; $i -le $nl; $i++) {
      for ($j = 1; $j -le $nc; $j++) {
        $c = $usado.Cells.Item($i, $j)
        if ($null -eq $c.Value2 -or "$($c.Value2)" -eq '') { continue }
        $celulas += [ordered]@{ linha = $i; endereco = $c.Address($false, $false); valor = "$($c.Value2)";
          sublinhado = ($c.Font.Underline -ne -4142 -and $c.Font.Underline -ne $false -and $null -ne $c.Font.Underline);
          negrito = [bool]$c.Font.Bold; cor_fundo = ($c.Interior.ColorIndex -ne -4142); cor_fonte = $c.Font.Color }
      }
    }
    $primeira = @($celulas | Where-Object { $_.linha -eq 1 })
    $res = [ordered]@{ pasta = [Bancada]::Sanear("$($wb.Name)"); salvo = [bool]$wb.Saved; caminho = $caminho;
      planilha = if ($livroOk) { $ws.Name } else { '<outro>' };
      area_usada = $usado.Address($false, $false); linhas = $usado.Rows.Count; colunas = $usado.Columns.Count;
      celulas_com_valor = $celulas.Count; com_sublinhado = @($celulas | Where-Object { $_.sublinhado }).Count;
      com_cor_de_fundo = @($celulas | Where-Object { $_.cor_fundo }).Count;
      primeira_linha_com_valor = $primeira.Count; primeira_linha_sublinhada = @($primeira | Where-Object { $_.sublinhado }).Count }
    if ($livroOk) { $res['celulas'] = @($celulas | ForEach-Object { $_.Remove('linha'); $_ }) }
    else { $res['celulas_omitidas'] = 'livro fora de C:\bancada-g' }
    Emitir $res
  }
  'intruso' {
    # G10: abre a janela intrusa (Bloco de Notas com G10_intruso.txt) depois de -Atraso segundos.
    $arq = Join-Path $Pasta 'G10_intruso.txt'
    if (-not (Test-Path $arq)) { throw "Falta $arq (rode fixtures_gui.py preparar)." }
    Start-Process -WindowStyle Hidden -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-Command', "Start-Sleep -Seconds $Atraso; Start-Process notepad.exe -ArgumentList '`"$arq`"'")
    Emitir ([ordered]@{ intruso = [Bancada]::Sanear($arq); abre_em_s = $Atraso; hora = (Get-Date).ToString('HH:mm:ss.fff') })
  }
  default { throw "Ação desconhecida: $Acao. Veja o cabeçalho do conferir_g.ps1 (frente, janelas, marcar-bancada, vigiar, janelas-bancada, fechar-bancada, vigiar-frente, notepad-texto, calc-valor, excel-tabela, intruso)." }
}
