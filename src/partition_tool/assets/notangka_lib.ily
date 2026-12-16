% ============================================================================
% notangka_lib.ily — Bibliothèque autonome LilyPond pour Not Angka (Indonésie)
% Style choral compact (inspiré des partitions Not Angka SATB traditionnelles)
% Compatible LilyPond 2.22+ / 2.24+ / 2.26+
% ============================================================================

\version "2.24.0"

#(define (na-note-head-callback deg alt oct)
   "Génère le stencil d'un chiffre Not Angka (1-7) avec altération (/ ou \\) et points d'octave."
   (lambda (grob)
     (let* ((base-stil (grob-interpret-markup grob
                         (markup #:normal-text #:fontsize 0.6 (number->string deg))))
            (x-ext (ly:stencil-extent base-stil X))
            (y-ext (ly:stencil-extent base-stil Y))
            (x-mid (* 0.5 (+ (car x-ext) (cdr x-ext))))
            (y-mid (* 0.5 (+ (car y-ext) (cdr y-ext))))
            (half-w (max 0.45 (* 0.60 (- (cdr x-ext) (car x-ext)))))
            (half-h (max 0.62 (* 0.58 (- (cdr y-ext) (car y-ext)))))
            (with-acc
             (cond
              ;; Dièse (#) : barre oblique montante /
              ((> alt 0)
               (ly:stencil-add
                base-stil
                (make-line-stencil 0.11
                                   (- x-mid half-w) (- y-mid half-h)
                                   (+ x-mid half-w) (+ y-mid half-h))))
              ;; Bémol (b) : barre oblique descendante \
              ((< alt 0)
               (ly:stencil-add
                base-stil
                (make-line-stencil 0.11
                                   (- x-mid half-w) (+ y-mid half-h)
                                   (+ x-mid half-w) (- y-mid half-h))))
              (else base-stil)))
            ;; Points d'octave centrés au-dessus (oct > 0) ou en dessous (oct < 0)
            (dot-r 0.12)
            (dot-gap 0.36)
            (dot-stil (make-circle-stencil dot-r 0.0 #t)))
       (cond
        ((> oct 0)
         (let loop ((i 1) (st with-acc))
           (if (> i oct)
               st
               (let ((y-pos (+ (cdr y-ext) 0.28 (* (- i 1) dot-gap))))
                 (loop (+ i 1)
                       (ly:stencil-add
                        st
                        (ly:stencil-translate dot-stil (cons x-mid y-pos))))))))
        ((< oct 0)
         (let ((n (- oct)))
           (let loop ((i 1) (st with-acc))
             (if (> i n)
                 st
                 (let ((y-pos (- (car y-ext) 0.28 (* (- i 1) dot-gap))))
                   (loop (+ i 1)
                         (ly:stencil-add
                          st
                          (ly:stencil-translate dot-stil (cons x-mid y-pos)))))))))
        (else with-acc)))))

#(define (na-rest-stencil grob)
   "Dessine le chiffre 0 pour un silence."
   (grob-interpret-markup grob (markup #:normal-text #:fontsize 0.6 "0")))

#(define (na-dot-stencil grob)
   "Dessine un point de prolongation (.) fin centré sur la ligne des chiffres."
   (let* ((dot (make-circle-stencil 0.13 0.0 #t)))
     (ly:stencil-translate dot (cons 0.42 0.42))))

#(define (na-single-flag-stencil grob)
   "Dessine 1, 2 ou 3 fines barres horizontales au-dessus d'une croche/double/triple isolée."
   (let* ((stem (ly:grob-parent grob X))
          (dur-log (if (ly:grob? stem) (ly:grob-property stem 'duration-log 3) 3))
          (bars (max 0 (- dur-log 2))))
     (if (<= bars 0)
         empty-stencil
         (let loop ((i 0) (st empty-stencil))
           (if (>= i bars)
               st
               (let* ((y-pos (- 0.0 (* i 0.36)))
                      (line (make-line-stencil 0.15 -0.52 y-pos 0.52 y-pos)))
                 (loop (+ i 1) (ly:stencil-add st line))))))))

% Note Not Angka : \na #degré #altération #octave durée (b' = ligne centrale y=0, aligné avec silences 0, barres | et ligatures)
na =
#(define-music-function (deg alt oct dur) (integer? integer? integer? ly:duration?)
   #{
     \tweak stencil #(na-note-head-callback deg alt oct)
     b' $dur
   #})

% Point de prolongation (lié avec ~ à la note précédente, ignoré par \addlyrics)
naDot =
#(define-music-function (dur) (ly:duration?)
   #{
     \tweak stencil #na-dot-stencil
     b' $dur
   #})

% Portée Not Angka compacte (style partition chorale indonésienne)
notAngkaStaffSettings = \with {
  \remove "Clef_engraver"
  \remove "Key_engraver"
  \remove "Time_signature_engraver"
  \override StaffSymbol.line-count = #1
  \override StaffSymbol.transparent = ##t
  \override BarLine.bar-extent = #'(-0.75 . 1.55)
  \override BarLine.hair-thickness = #1.2
  \override VerticalAxisGroup.staff-staff-spacing =
    #'((basic-distance . 2.9)
       (minimum-distance . 2.5)
       (padding . 0.35)
       (stretchability . 0.5))
  \override InstrumentName.font-family = #'serif
  \override InstrumentName.self-alignment-X = #RIGHT
  \override ShortInstrumentName.font-family = #'serif
  \override ShortInstrumentName.self-alignment-X = #RIGHT
}

% Voix Not Angka (ligatures horizontales fines au-dessus, liaisons courbes en dessous)
notAngkaVoiceSettings = {
  \stemUp
  \slurDown
  \override Stem.stencil = #point-stencil
  \override Stem.length = #5.2
  \override Beam.damping = #+inf.0
  \override Beam.positions = #'(2.6 . 2.6)
  \override Beam.beam-thickness = #0.20
  \override Beam.length-fraction = #0.60
  \override Slur.height-limit = #1.1
  \override Slur.thickness = #1.0
  \override Flag.stencil = #na-single-flag-stencil
  \override Rest.stencil = #na-rest-stencil
  \override MultiMeasureRest.stencil = #na-rest-stencil
  \override Dots.stencil = ##f
  \override Tie.stencil = ##f
  \override Accidental.stencil = ##f
}
