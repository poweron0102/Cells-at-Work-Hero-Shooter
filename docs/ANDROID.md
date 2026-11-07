# Porte Android — primeira etapa

Branch: `feat/android-touchscreen`.

O cliente compartilhado já tem um modo de entrada por toque testável no PC.
**Ainda não existe um APK gerado nem uma execução validada no Android.**
Esta etapa resolve entrada/interface e prepara shaders; a próxima é o runtime
nativo. A compatibilidade PC–Android só poderá ser confirmada com ambos em rede.

## Experimentar agora no PC

Abra `Jogar Touch.bat` ou execute:

```powershell
.venv\Scripts\python.exe main.py --touch
.venv\Scripts\python.exe main.py --touch --training
.venv\Scripts\python.exe main.py --touch --join 192.168.1.100 --name Celular
```

O mouse simula um dedo para experimentar cada controle. Os testes automatizados
injetam vários dedos simultâneos. O modo normal continua com teclado/mouse.
O modo touch é selecionado automaticamente quando o interpretador é Android.

- Joystick esquerdo: movimento analógico com zona morta e velocidade limitada.
- Arrastar a metade direita: mira; arrastar TIRO ou SEC. também mira enquanto
  mantém disparo ou ação secundária, permitindo andar/mirar/atirar com dois dedos.
- TIRO: segurar para armas automáticas; B Cell exige soltar e tocar novamente,
  conforme a regra da mesma arma no PC. SEC. mantém o zoom do B Cell.
- PULO, CORRER, REC., HAB. e ESP.: salto, corrida, recarga, habilidade e especial.
  Habilidade e ação secundária mostram recarga; especial mostra a carga.
- Bactérias: segurar COLONIA para construir; ENTREGAR transfere recursos.
- MENU abre a pausa; CONTINUAR volta. A partida em rede continua nesse menu.
- Na morte, os botões existentes escolhem herói/renascimento; ALIADO alterna
  o espectador quando as regras permitem acompanhar aliados.
- Nome e IP têm teclado na tela, incluindo apagar, limpar e concluir.

Os contatos usam IDs estáveis, mantendo sua função até levantar o dedo.
Pausa, perda de foco, morte/respawn e mudança de tamanho cancelam gestos; dedos
que já estavam na tela precisam ser levantados para reativar as ações.
A HUD e as áreas de toque compartilham o canvas 1280×720 com margens para
outras proporções. Ajustes para recortes de tela e ergonomia ainda exigem aparelho.

## Código compartilhado e rede

`touch.py` produz o mesmo dicionário local de comandos de `PlayerInput`.
Não há mensagens de rede novas: heróis, dano, objetivos, inventário, regras e
transporte TCP/UDP são compartilhados. O movimento analógico chega ao controlador
de física; diagonais de teclado continuam limitadas à velocidade máxima.

Os shaders de cenário, céu e personagens escolhem GLSL 330 ou GLSL ES 100 pelo
renderer ativo, independentemente de usar toque. O passe da arma seleciona
`libGLESv2.so` no Android para limpar a profundidade.

Use a mesma revisão do código e os mesmos assets em todos os participantes.
A rede continua sendo LAN, TCP e UDP na porta 25765. `127.0.0.1` no telefone
aponta para o próprio telefone; para entrar no PC é necessário seu IPv4 na LAN.
Não há matchmaking ou transporte pela internet implementados nesta etapa.

## Validação disponível

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe scripts/check_touch.py
.venv\Scripts\python.exe scripts/check_multiplayer.py
.venv\Scripts\python.exe scripts/check_scenes.py
```

Validação desta etapa: 96 testes unitários/integração passando, incluindo 16 novos;
simulação multiplayer com seis processos passando; todas as cenas e limpeza de
recursos passando. `check_touch.py` exercita o cliente real com contatos simulados:
teclado, movimento com tiro e mira, pausa/continuação, morte e construção/soltura.
As capturas ficam em `.scratch/mobile/`.

Os três pares de shaders ES também compilaram no driver OpenGL do PC. Isso é uma
verificação adicional de sintaxe; não substitui teste em GPU OpenGL ES Android.

## Trabalho restante até o APK

### 1. Prova do runtime Android ARM64

O projeto atual depende de `raylib==6.0.1.0` (módulos `pyray`/`raylib`, CFFI),
`numpy==2.5.3` e `pybullet==3.2.7`, no Python 3.14. Os binários Windows da `.venv`
não podem ser incluídos no APK. O binding Python de raylib lista desktop e web
entre as plataformas suportadas; o suporte Android da biblioteca C não fornece
automaticamente um pacote Android para o binding Python.

Próximo marco: abrir uma janela raylib Android com Python embarcado, importar
os mesmos módulos nativos, carregar um GLB e simular uma cápsula PyBullet.
Investigar o bootstrap NativeActivity de raylib com CPython embarcado e compilar
as extensões para a mesma ABI/versão do interpretador. Esse bootstrap ainda não
está implementado neste repositório. Se mudar a versão do Python para atender
ao toolchain, validar também o PC e a serialização antes de adotar a mudança.

Não basta acrescentar um `buildozer.spec`: extensões nativas sem receita exigem
cross-compilação, e a janela/loop de raylib precisa estar ligada à Activity.
O bootstrap SDL de um empacotador não deve criar uma segunda janela concorrente.

### 2. Empacotamento reproduzível

Instalar e fixar SDK/NDK/toolchain; implementar o projeto Android e o build de
debug com assinatura de desenvolvimento. Java 17 foi localizado neste ambiente,
mas SDK/NDK/adb não foram localizados nos caminhos usuais inspecionados.
Ainda não há comando de build de APK disponível.

O pacote deve incluir apenas os módulos runtime e assets utilizados (GLB, JSON,
fontes, retratos e áudio), extraindo-os para uma pasta interna acessível pelos
loaders existentes. Excluir `.venv`, `.git`, `.blend`, referências, logs, testes
e ferramentas Blender. Resolver diretório de trabalho e diretório gravável de
logs/capturas no bootstrap, em vez de presumir um diretório desktop.

Configurar landscape, tela cheia, multitouch, permissões de rede e o ciclo de
vida Android, incluindo voltar, suspensão, retomada e recriação do contexto GL.
Verificar os requisitos de acesso à LAN da versão Android alvo ao implementar
as permissões. Não há configuração de manifest já validada nesta etapa.

### 3. Qualificação em telefone e PC

Instalar o APK via adb, executar treino do menu ao resultado apenas por toque,
testar os oito heróis e ambos os times, incluindo zoom, tiros por toque,
habilidades, coleta, construção, entrega, troca de herói, respawn e espectador.
Validar botões com vários dedos, recortes de tela e diferentes proporções.

Testar PC anfitrião + Android cliente e Android anfitrião + PC cliente na mesma
LAN, com seis participantes, entrada/saída e perda/retomada de conexão.
Medir tempo de frame, memória, aquecimento, áudio e estabilidade antes de
definir aparelho mínimo, qualidade gráfica e metas de desempenho.

O porte estará concluído quando houver build reproduzível de APK, instalação e
partida completa por toque em dispositivo real, além das partidas mistas com PC.

## Referências do runtime

- [Binding Python de raylib: plataformas e build](https://github.com/electronstudio/raylib-python-cffi)
- [raylib: biblioteca C multiplataforma](https://www.raylib.com/)
- [python-for-android: extensões e receitas de compilação](https://python-for-android.readthedocs.io/en/develop/quickstart.html)
