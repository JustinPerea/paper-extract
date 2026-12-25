"""Names of LaTeX symbols and the characters they print, beyond the ones texmath.py lists itself: LaTeX, AMS, stmaryrd, wasysym, textcomp and mathtools
names, after the tables of the unicode-math package and LaTeX's own utf8 definitions. One "name character" pair between bars."""

SYMBOLS = dict(pair.split(" ", 1) for pair in """
AA Å | AE Æ | And & | Bbbk 𝕜 | BibTeX BibTeX | Bowtie ⋈ | Bumpeq ≎ | Cap ⋒ | Coloneqq ⩴ | Cup ⋓ | DH Ð | DJ Đ | Diamond ◇ | Doteq ≑ | EUR € |
Earth ♁ | Finv Ⅎ | Game ⅁ | IJ Ĳ | Join ⋈ | LaTeX LaTeX | LaTeXe LaTeX2ε | Lleftarrow ⇚ | Longleftrightarrow ⟺ | Longmapsfrom ⟽ |
Longmapsto ⟾ | Lsh ↰ | Mapsfrom ⤆ | Mapsto ⤇ | NG Ŋ | OE Œ | Rrightarrow ⇛ | Rsh ↱ | SS ẞ | Square □ | Subset ⋐ | Sun ☉ | Supset ⋑ | TH Þ |
TeX TeX | Updownarrow ⇕ | Vdash ⊩ | Vvdash ⊪ | Yup ⅄ | aa å | ae æ | aquarius ♒ | arccot arccot | aries ♈ | astrosun ☉ | backepsilon ϶ |
backprime ‵ | backsim ∽ | backsimeq ⋍ | barwedge ⊼ | beth ℶ | between ≬ | bigcirc ◯ | biginterleave ⫼ | bigodot ⨀ | bigsqcap ⨅ | bigsqcup ⨆ |
bigstar ★ | bigtriangledown ▽ | bigtriangleup △ | biguplus ⨄ | bigvee ⋁ | bigwedge ⋀ | blacklozenge ⧫ | blacksmiley ☻ | blacksquare ■ |
blacktriangle ▴ | blacktriangledown ▾ | blacktriangleleft ◀ | blacktriangleright ▶ | bmod mod | bowtie ⋈ | boxast ⧆ | boxbar ◫ | boxbox ⧈ |
boxbslash ⧅ | boxcircle ⧇ | boxdot ⊡ | boxminus ⊟ | boxplus ⊞ | boxtimes ⊠ | bumpeq ≏ | cancer ♋ | capricornus ♑ | cdotp · | celsius °C |
cent ¢ | centerdot · | circeq ≗ | circlearrowleft ↺ | circlearrowright ↻ | circledR ® | circledS Ⓢ | circledast ⊛ | circledcirc ⊚ |
circleddash ⊝ | clubsuit ♣ | cmark ✓ | coloneqq ≔ | colonequals ≔ | complement ∁ | csch csch | curlyeqprec ⋞ | curlyeqsucc ⋟ | curlyvee ⋎ |
curlywedge ⋏ | curvearrowleft ↶ | curvearrowright ↷ | daleth ℸ | dasharrow ⇢ | dashleftarrow ⇠ | dashrightarrow ⇢ | dblcolon ∷ | degree ° |
dh ð | diagdown ⟍ | diagup ⟋ | diameter ⌀ | diamondsuit ♢ | digamma ϝ | div ÷ | divideontimes ⋇ | dj đ | doteqdot ≑ | dotplus ∔ | dotsb ⋯ |
dotsc … | dotsi ⋯ | dotsm ⋯ | dotso … | doublebarwedge ⩞ | doublecap ⋒ | doublecup ⋓ | downdownarrows ⇊ | downharpoonleft ⇃ |
downharpoonright ⇂ | earth ♁ | eighthnote ♪ | eqcirc ≖ | eqqcolon ≕ | eqsim ≂ | eqslantgtr ⪖ | eqslantless ⪕ | eth ð | euro € |
fallingdotseq ≒ | female ♀ | frown ⌢ | gemini ♊ | geqq ≧ | ggg ⋙ | gggtr ⋙ | gimel ℷ | gnapprox ⪊ | gneq ⪈ | gneqq ≩ | gnsim ⋧ | gt > |
gtrapprox ⪆ | gtrdot ⋗ | gtreqless ⋛ | gtreqqless ⪌ | gtrless ≷ | guillemetleft « | guillemetright » | guillemotleft « | guillemotright » |
guilsinglleft ‹ | guilsinglright › | gvertneqq ≩ | heartsuit ♡ | hexagon ⎔ | hookleftarrow ↩ | hslash ℏ | idotsint ∫⋯∫ | iiint ∭ | ij ĳ |
injlim inj lim | intercal ⊺ | interleave ⫴ | jupiter ♃ | lbag ⟅ | lbrack [ | ldotp . | ldq “ | leadsto ⇝ | leftarrowtail ↢ |
leftarrowtriangle ⇽ | leftharpoondown ↽ | leftharpoonup ↼ | leftleftarrows ⇇ | leftmoon ☾ | leftrightarrows ⇆ | leftrightarrowtriangle ⇿ |
leftrightharpoons ⇋ | leftrightsquigarrow ↭ | leftthreetimes ⋋ | leo ♌ | leqq ≦ | lessapprox ⪅ | lessdot ⋖ | lesseqgtr ⋚ | lesseqqgtr ⪋ |
lgroup ⟮ | libra ♎ | lightning ↯ | llbracket ⟦ | lll ⋘ | llless ⋘ | llparenthesis ⦇ | lmoustache ⎰ | lnapprox ⪉ | lneq ⪇ | lneqq ≨ | lnsim ⋦ |
longmapsfrom ⟻ | looparrowleft ↫ | looparrowright ↬ | lozenge ◊ | lq ‘ | lt < | ltimes ⋉ | lvertneqq ≨ | male ♂ | mapsfrom ↤ | mars ♂ |
mathdollar $ | mathellipsis … | mathparagraph ¶ | mathsection § | mathsterling £ | measuredangle ∡ | mercury ☿ | mho ℧ | micro µ | mod mod |
mp ∓ | multimap ⊸ | nLeftarrow ⇍ | nLeftrightarrow ⇎ | nRightarrow ⇏ | nVDash ⊯ | nVdash ⊮ | ncong ≇ | neptune ♆ | nexists ∄ | ng ŋ |
ngeqq ≱ | ngeqslant ≱ | nleftarrow ↚ | nleftrightarrow ↮ | nleqq ≰ | nleqslant ≰ | nmid ∤ | notni ∌ | nparallel ∦ | nprec ⊀ | npreceq ⋠ |
nrightarrow ↛ | nshortmid ∤ | nshortparallel ∦ | nsim ≁ | nsubseteq ⊈ | nsubseteqq ⊈ | nsucc ⊁ | nsucceq ⋡ | nsupseteq ⊉ | nsupseteqq ⊉ |
ntriangleleft ⋪ | ntrianglelefteq ⋬ | ntriangleright ⋫ | ntrianglerighteq ⋭ | nvDash ⊭ | nvdash ⊬ | nwarrow ↖ | obar ⌽ | obslash ⦸ | oe œ |
ogreaterthan ⧁ | ohm Ω | oiint ∯ | olessthan ⧀ | oslash ⊘ | owns ∋ | pentagon ⬠ | permil ‰ | perthousand ‰ | pisces ♓ | pitchfork ⋔ |
pluto ♇ | precapprox ⪷ | preccurlyeq ≼ | precnapprox ⪹ | precneqq ⪵ | precnsim ⋨ | precsim ≾ | projlim proj lim | quarternote ♩ |
quotedblbase „ | quotesinglbase ‚ | ratio : | rbag ⟆ | rbrack ] | rdq ” | recorder ⌕ | restriction ↾ | rgroup ⟯ | rightarrowtail ↣ |
rightarrowtriangle ⇾ | rightharpoondown ⇁ | rightharpoonup ⇀ | rightleftarrows ⇄ | rightmoon ☽ | rightrightarrows ⇉ | rightsquigarrow ⇝ |
rightthreetimes ⋌ | risingdotseq ≓ | rmoustache ⎱ | rq ’ | rrbracket ⟧ | rrparenthesis ⦈ | rtimes ⋊ | sagittarius ♐ | saturn ♄ | scorpio ♏ |
sech sech | shortparallel ∥ | slash / | smallfrown ⌢ | smallint ∫ | smallsetminus ∖ | smallsmile ⌣ | smile ⌣ | spadesuit ♠ |
sphericalangle ∢ | sqcap ⊓ | sqcup ⊔ | sqsubset ⊏ | sqsupset ⊐ | ss ß | sslash ⫽ | subseteqq ⫅ | subsetneqq ⫋ | subsetplus ⪿ | succapprox ⪸ |
succcurlyeq ≽ | succnapprox ⪺ | succneqq ⪶ | succnsim ⋩ | succsim ≿ | sun ☼ | supseteqq ⫆ | supsetneq ⊋ | supsetneqq ⫌ | supsetplus ⫀ |
surd √ | swarrow ↙ | talloblong ⫾ | taurus ♉ | textacutedbl ˝ | textasciiacute ´ | textasciibreve ˘ | textasciicaron ˇ | textasciicircum ^ |
textasciidieresis ¨ | textasciimacron ¯ | textasteriskcentered ∗ | textbaht ฿ | textbardbl ‖ | textbigcircle ◯ | textblank ␢ |
textbraceleft { | textbraceright } | textbrokenbar ¦ | textbullet • | textcelsius ℃ | textcent ¢ | textcircledP ℗ | textcolonmonetary ₡ |
textcompwordmark ‌ | textcopyright © | textcurrency ¤ | textdagger † | textdaggerdbl ‡ | textdegree ° | textdiscount ⁒ | textdiv ÷ |
textdollar $ | textdong ₫ | textdownarrow ↓ | textellipsis … | textemdash — | textendash – | textestimated ℮ | texteuro € | textexclamdown ¡ |
textflorin ƒ | textfractionsolidus ⁄ | textinterrobang ‽ | textlangle ⟨ | textleftarrow ← | textlira ₤ | textlnot ¬ | textmho ℧ |
textminus − | textmu µ | textmusicalnote ♪ | textnaira ₦ | textnumero № | textohm Ω | textonehalf ½ | textonequarter ¼ | textonesuperior ¹ |
textopenbullet ◦ | textordfeminine ª | textordmasculine º | textparagraph ¶ | textperiodcentered · | textpertenthousand ‱ |
textperthousand ‰ | textpeso ₱ | textpm ± | textquestiondown ¿ | textquotedbl " | textquotedblleft “ | textquotedblright ” | textquoteleft ‘ |
textquoteright ’ | textquotesingle ' | textrangle ⟩ | textrecipe ℞ | textreferencemark ※ | textregistered ® | textrightarrow → |
textsection § | textservicemark ℠ | textsterling £ | textthreequarters ¾ | textthreesuperior ³ | texttimes × | texttrademark ™ |
texttwosuperior ² | textunderscore _ | textuparrow ↑ | textwon ₩ | textyen ¥ | th þ | thickapprox ≈ | thicksim ∼ | triangledown ▽ |
triangleleft ◁ | trianglelefteq ⊴ | triangleq ≜ | triangleright ▷ | trianglerighteq ⊵ | twoheadleftarrow ↞ | twoheadrightarrow ↠ |
twonotes ♫ | upalpha α | upbeta β | upchi χ | updelta δ | upepsilon ε | upeta η | upgamma γ | upharpoonleft ↿ | upharpoonright ↾ |
uplambda λ | uplus ⊎ | upmu μ | upnu ν | upomega ω | upphi φ | uppi π | uppsi ψ | uprho ρ | upsigma σ | uptau τ | uptheta θ | upuparrows ⇈ |
upxi ξ | uranus ♅ | vDash ⊨ | varDelta Δ | varGamma Γ | varLambda Λ | varOmega Ω | varPhi Φ | varPi Π | varPsi Ψ | varSigma Σ | varTheta Θ |
varUpsilon Υ | varXi Ξ | varhexagon ⬡ | varliminf lim inf | varlimsup lim sup | varpropto ∝ | varsubsetneq ⊊ | varsubsetneqq ⫋ |
varsupsetneq ⊋ | varsupsetneqq ⫌ | vartriangle △ | vartriangleleft ⊲ | vartriangleright ⊳ | vcentcolon : | veebar ⊻ | venus ♀ | virgo ♍ |
wr ≀ | xmark ✗
""".replace("\n", " ").strip().split(" | "))
