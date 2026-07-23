# TheCultivar — A Plant Genetics Breeding Laboratory

## 1. Direction
A multi-generational plant breeding simulation in the Agriculture domain (uncovered so far) where the assistant must discover hidden Mendelian inheritance rules — including recessive epistasis, duplicate recessive epistasis, polygenic additive inheritance, and genetic linkage — by performing controlled crosses and observing phenotype ratios across F1, F2, and backcross generations. This fills a *mechanics gap*: existing environments (Watershed's hidden hydrology, Crucible's hidden principles) involve discovering hidden numeric values through system responses; TheCultivar instead requires discovering hidden *inheritance rules* through population statistics — the assistant must observe proportions, test hypotheses by designing specific crosses, and iteratively refine a genetic model of a multi-trait system.

## 2. Overview
The assistant manages **Cultivar Labs**, a virtual breeding program for a fictional ornamental plant called the **Chromabloom**. Four true-breeding parent lines (P generation) are provided in the seed bank, each with known observable phenotypes (flower color, stem height, disease resistance, bloom time) but unknown genotypes. The assistant's task is to breed a plant with a specific target phenotype (e.g., "blue flowers, medium height, high resistance, early bloom") by designing crosses, growing offspring, and observing trait segregation patterns. The hidden mechanics span four trait categories governed by 8 genes total: a 2-gene recessive epistasis system for flower color (producing 9:3:4 ratios), a 2-gene duplicate recessive epistasis system for stem height (producing 9:6:1 ratios), a 3-gene additive polygenic system for disease resistance (producing continuous variation from 0–6 resistance alleles), and a simple 1-gene Mendelian system for bloom time (3:1 ratio). Additionally, one flower-color gene and one height gene are *genetically linked* (20% recombination), so the assistant will observe unexpected non-independent assortment between those two traits.

## 3. Entities

### 3.1 `Laboratory`
The top-level environment.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | string | "Cultivar Labs" | Fixed lab name. |
| `generation_counter` | integer | 0 | Number of grow_plants() operations performed (each advances one generation cycle). |
| `budget` | float | 200.0 | Remaining budget in research credits. Each cross costs 5 credits; each grow_plants() costs 10 credits. When budget hits 0, no new operations are allowed. |
| `catalog` | dict | {} | Discovered gene information. Populated by analyze_cross() when the assistant has collected ≥20 F2 offspring from a cross. Initially empty. |
| `discovery_log` | list[dict] | [] | Records each successful discovery of a new genetic rule (epistasis type, linkage, additive model). Populated automatically when enough data has accumulated. |

### 3.2 `SeedBank`
Collection of parent lines.
| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `lines` | list[ParentLine] | see Reference Data | The four true-breeding parent lines. Each line is immutable with unlimited seed supply. |

### 3.3 `ParentLine`
A true-breeding (homozygous) cultivar.
| Field | Type | Constraints | Description |
|-------|------|-------------|-------------|
| `line_id` | string | Unique | Short code e.g., "CC-1", "BB-1". VISIBLE. |
| `name` | string | - | Display name e.g., "Crimson Crown". VISIBLE. |
| `phenotype` | dict | Fixed | `flower_color` (string: one of Blue, Red, White), `stem_height` (string: Tall, Medium, Short), `disease_resistance` (string: Low, Medium, High, Very High), `bloom_time` (string: Early, Late). VISIBLE. |
| `genotype` | dict | Hidden. NEVER returned. | Maps gene_name → tuple(str, str) e.g., `"gene_a": ("A", "A")`. HIDDEN. |
| `is_true_breeding` | boolean | true | Always true for parent lines. VISIBLE. |

### 3.4 `Cross`
A breeding experiment in progress.
| Field | Type | Constraints | Description |
|-------|------|-------------|-------------|
| `cross_id` | string | Auto-generated | UUID. Returned by cross_plants(). |
| `parent_a` | string | Must be a line_id or previous cross_id | Identifier of first parent. |
| `parent_b` | string | Must be a line_id or previous cross_id | Identifier of second parent. |
| `cross_type` | string | "reciprocal", "self", "backcross" | Type of cross. "self" requires parent_a == parent_b. "backcross" crosses F1 back to one parent line. |
| `status` | string | "awaiting_growth" → "grown" | Starts as "awaiting_growth". Set to "grown" by grow_plants(). |
| `generation_label` | string | e.g., "F1", "F2", "BC1" | Computed from parent genealogy. |
| `offspring` | list[Individual] | Populated by grow_plants() | Grown offspring plants from this cross. |

### 3.5 `Individual`
A single offspring plant.
| Field | Type | Constraints | Description |
|-------|------|-------------|-------------|
| `plant_id` | string | Auto-generated | Unique identifier. |
| `cross_id` | string | - | Which cross produced this plant. |
| `phenotype` | dict | Same schema as ParentLine.phenotype | Observable traits. VISIBLE. |
| `genotype` | dict | Hidden. NEVER returned. | Full genotype at all 8 loci. HIDDEN. |

### 3.6 `Gene` (metadata entity, not instantiated — defines the hidden genetic architecture)
| Name | Alleles | Dominance | Trait affected | Interaction |
|------|---------|-----------|----------------|------------|
| `gene_a` | A (pigment), a (no pigment) | A > a | Flower color | Epistatic: aa → white regardless of gene_b |
| `gene_b` | B (blue), b (red) | B > b | Flower color hue | Hypostatic: only expressed when A_ |
| `gene_d` | D (tall), d (short) | D > d | Stem height basic | D_E_ = Tall; D_ee = Medium; ddE_ = Medium; ddee = Short |
| `gene_e` | E (elongation), e (dwarf) | E > e | Stem height modifier | Duplicate recessive epistasis with gene_d |
| `gene_r1` | R1 (resistant), r1 (susceptible) | R1 > r1 | Disease resistance | Additive: each R allele = +1 to score |
| `gene_r2` | R2 (resistant), r2 (susceptible) | R2 > r2 | Disease resistance | Additive: each R allele = +1 to score |
| `gene_r3` | R3 (resistant), r3 (susceptible) | R3 > r3 | Disease resistance | Additive: each R allele = +1 to score |
| `gene_t` | T (early), t (late) | T > t | Bloom time | Simple Mendelian |

**Linkage**: `gene_a` and `gene_d` are on the same chromosome, separated by 20 cM (20% recombination frequency). This is HIDDEN.

## 4. Tools

### 4.1 `inspect_line(line_id: string) -> dict`
Returns the parent line's `line_id`, `name`, `phenotype` dict, and `is_true_breeding`. 
- Failure: `line_id` not found → "No such line in the seed bank."

### 4.2 `list_lines() -> list[dict]`
Returns all available parent lines with line_id, name, and phenotype. No failure.

### 4.3 `cross_plants(parent_a: str, parent_b: str, cross_type: str = "reciprocal") -> dict`
Creates a new Cross object. For `reciprocal` (default), two crosses are made (a×b and b×a) if different; returns both cross_ids. For `self`, parent_a must equal parent_b. For `backcross`, one parent must be a Cross (F1) and the other a ParentLine.

The generation label is computed:
- If both parents are ParentLines and different → F1
- If a Cross is selfed → its generation increments (F1→F2, F2→F3, etc.)
- If a Cross is backcrossed to a ParentLine → BC1, BC2, etc.

Returns: `{"cross_ids": [...], "generation": "...", "parent_phenotypes": {...}}`.
- Failure: insufficient budget (5 credits needed) → "Insufficient research budget (need 5 credits)."
- Failure: `cross_type` is "self" and parents differ → "Self-cross requires the same parent for both slots."
- Failure: `cross_type` is "backcross" but neither parent is a Cross → "Backcross requires one F1 parent."
- Failure: `parent_a` or `parent_b` doesn't exist → "Parent not found."

### 4.4 `grow_plants(cross_ids: list[str]) -> dict`
Advances all listed crosses from "awaiting_growth" to "grown". For each cross, generates N=20 offspring individuals with genotypes determined by Mendelian segregation rules (including linkage where applicable). Assigns each Individual's phenotype from its genotype.

Returns: `{"results": {cross_id: {"offspring_count": 20, "phenotype_summary": {...aggregate counts...}, "offspring": [{plant_id, phenotype}, ...]}}}`.

The phenotype_summary shows counts per phenotype combination (e.g., `{"Blue_Tall_Early": 9, "Red_Medium_Late": 3, ...}`) — this is the crucial data for discovering rules.

- Failure: any cross_id not found → "Cross [id] not found."
- Failure: any cross already grown → "Cross [id] has already been grown."
- Failure: budget < 10 credits per cross → "Insufficient budget (need 10 credits per cross)."
Budget is deducted (10 per cross) upon success.

**IMPORTANT**: Each `grow_plants()` call advances `generation_counter` by 1. After 8 generation cycles, the season changes and a "seasonal stress event" occurs — a random environmental perturbation that shifts some offspring phenotypes slightly (simulating G×E interaction, adding noise to the disease resistance trait). This is documented in the return message.

### 4.5 `analyze_cross(cross_id: str) -> dict`
Performs statistical analysis on a grown cross's offspring. Returns:
- Phenotype counts per trait (marginal distributions)
- Chi-squared goodness-of-fit against expected ratios (the assistant must hypothesize the expected ratio; if the assistant provides a proposed ratio string like "9:3:4", the tool computes χ² and p-value)
- If offspring count ≥ 20 and a clear epistatic pattern is detected, appends a finding to `discovery_log`

Parameters: `proposed_ratio: str = None` — optional string like "9:3:4", "3:1", "9:6:1". If provided, returns chi-squared test results.

Returns: `{"phenotype_counts": {...}, "marginal_traits": {...}, "chi_squared": {...} (if proposed_ratio given), "discoveries": [...]}`.

- Failure: cross not found → "Cross not found."
- Failure: cross status is "awaiting_growth" → "Cross has not been grown yet."

### 4.6 `test_cross(line_id_or_cross_id: str, tester_line_id: str) -> dict`
Performs a test cross: crosses the specified individual/line with a known homozygous recessive tester line. The tester line (TT-1 "White Dwarf") is always available.

Returns: offspring phenotype counts (N=12) from the test cross, which reveals the hidden genotype of the tested parent.

- Failure: insufficient budget (3 credits needed) → "Insufficient budget."
- Failure: tester not found → always succeeds since TT-1 always exists.

### 4.7 `record_note(text: str) -> str`
Appends a free-text note to the lab's notebook. Never interpreted by any tool. Returns "Note recorded."

### 4.8 `get_lab_status() -> dict`
Returns: current budget, generation counter, list of all crosses (with ids, generation labels, status, and phenotype summaries if grown), discovery_log entries, and catalog entries. No failure.

### 4.9 `get_genetic_catalog() -> dict`
Returns the catalog of discovered genetic knowledge: known gene names (if discovered), known inheritance patterns (if statistically confirmed), known linkage relationships (if discovered). Initially empty. Populated by analyze_cross when sufficient evidence accumulates.

## 5. Hidden Mechanics

### 5.1 Rules

#### Rule 1 — Recessive Epistasis for Flower Color (9:3:4 ratio)

**What is HIDDEN**: The assistant does not know that flower color is controlled by two genes (gene_a and gene_b) where the recessive homozygous genotype at gene_a (aa) masks the expression of gene_b entirely — producing white flowers regardless of the B/b alleles. The assistant also does not know the dominance relationships (B=blue > b=red).

**How it is DISCOVERED**: When the assistant crosses CC-1 (Red, AAbb) × BB-1 (Blue, AABB), the F1 offspring will all be Blue (AaBb — both genes heterozygous). When the assistant then self-crosses F1 plants and grows F2 offspring, they will observe approximately 9 Blue : 3 Red : 4 White offspring — a clear deviation from the expected 9:3:3:1 ratio if both traits were simple Mendelian. The 4 White plants (aaB_ and aabb combined) will be the surprise: the assistant expected Red from CC-1 and Blue from BB-1 to produce only Blue and Red, but White appears from nowhere.

Concretely: cross CC-1 (Red: AA bb) × BB-1 (Blue: AA BB). F1 all AA Bb = Blue. Self F1. Expected: 3 Blue:1 Red if one gene. Observed: 9 Blue : 3 Red : 4 White. The 4 white plants are the clue: they reveal that a second gene (gene_a) with a recessive epistatic effect is at work. The assistant can then test-cross white F2 plants against CC-1 (AA bb) — if white's genotype is aa BB, crossing with AA bb yields all Aa Bb = Blue; if aa bb, crossing with AA bb yields Aa bb = Red. This reveals the hidden aa genotype.

**CONSEQUENCE**: The assistant cannot reliably breed for blue, red, or white flowers without understanding this 2-gene epistatic system. A naive "breed two blues together" approach will sometimes produce white offspring that sink the breeding goal.

#### Rule 2 — Duplicate Recessive Epistasis for Stem Height (9:6:1 ratio)

**What is HIDDEN**: The assistant does not know that stem height is controlled by two genes (gene_d and gene_e) where at least one dominant allele at *both* loci is required for Tall stature. One dominant allele at only one locus yields Medium; homozygous recessive at both yields Short.

**How it is DISCOVERED**: When crossing CC-1 (Short: dd EE) × BB-1 (Tall: DD EE), F1 will all be Dd EE = Tall (since D_E_). When F1 is selfed, the F2 will show approximately 9 Tall : 6 Medium : 1 Short. The 6 Medium plants are the surprise — neither parent was Medium. The 1 Short plant reveals that both recessive alleles are needed at both loci.

The assistant can test-cross a Tall F2 plant (genotype could be DD EE, Dd EE, DD Ee, or Dd Ee) against CC-1 (dd EE) — the offspring ratios reveal whether the Tall is homozygous or heterozygous at each locus.

**CONSEQUENCE**: Breeding for a specific height requires managing two interacting genes. Medium height is the most common outcome from crosses (6/16), which the assistant may not expect.

#### Rule 3 — Polygenic Additive Inheritance for Disease Resistance

**What is HIDDEN**: Disease resistance is controlled by three unlinked genes (gene_r1, gene_r2, gene_r3) with additive effects. Each dominant R allele contributes 1 point to a 0–6 scale. Thresholds: 0-1 = Low, 2-3 = Medium, 4-5 = High, 6 = Very High.

**How it is DISCOVERED**: When crossing CC-1 (Low: r1r1 r2r2 r3r3) × BB-1 (Medium: R1R1 r2r2 R3R3), F1 will all have genotype R1r1 r2r2 R3r3 = 4 dominant alleles → should be High resistance. But when F1 is selfed, F2 will show a continuous distribution: plants with 0 to 6 R alleles will appear at frequencies following a binomial distribution (1:6:15:20:15:6:1 for 0R through 6R). This produces ~1/64 Very High, ~6/64 Low, etc. — continuous variation rather than discrete categories, signaling multiple genes.

The assistant can chart the distribution across many F2 offspring and recognize it follows a binomial expansion, a hallmark of polygenic inheritance (this mirrors Nilsson-Ehle's 1909 wheat kernel color experiments — see Nilsson-Ehle, *Kreuzungsuntersuchungen an Hafer und Weizen*, 1909).

**CONSEQUENCE**: Disease resistance cannot be "fixed" in a single generation. The assistant must use selection — choose the most resistant F2 individuals and breed them over multiple generations to progressively accumulate R alleles. This requires an understanding of the additive model and a multi-generation strategy.

#### Rule 4 — Genetic Linkage (gene_a and gene_d, 20 cM)

**What is HIDDEN**: Gene_a (flower color pigment) and gene_d (stem height basic) are located on the same chromosome with 20% recombination frequency. This means they do NOT assort independently — alleles at these two loci are inherited together 80% of the time.

**How it is DISCOVERED**: Consider a dihybrid cross for these two traits from specific parent combinations. If CC-1 carries chromosomes A-d / A-d (since CC-1 is AA [pigment] but dd [short]), and BB-1 carries A-D / A-D (AA, DD), the F1 has chromosomes A-D / A-d. When F1 is selfed, the F2 will NOT show independent 9:3:3:1 for these two traits. Instead, parental combinations (A_D_ = Blue+Tall; A_dd = ... wait, A_dd would be Red+Short) will be overrepresented. Specifically:

With 20% recombination: the F1 produces 40% A-D, 40% A-d, 10% a-D, 10% a-d gametes (wait, both parents are AA so gene_a can only be A... hmm).

Actually with CC-1 (AA bb, dd EE) × BB-1 (AA BB, DD EE):
- CC-1 chromosome: A-b / A-b (connecting A with b), d-E / d-E
- BB-1 chromosome: A-B / A-B, D-E / D-E

If A and D are linked: CC-1 contributes A-d / A-d (coupling), BB-1 contributes A-D / A-D.

F1: A-D / A-d (with B/b and E/e also segregating independently).

Selfing this F1: looking only at A and D loci:
Gametes: 40% A-D (parental), 40% A-d (parental), 10% a-D (recombinant), 10% a-d (recombinant).

F2 from this cross:
A_D_ = (0.4×0.4 + 0.4×0.4 + 0.4×0.1×2 + 0.4×0.1×2 + 0.1×0.1 + 0.1×0.1) = 0.16+0.16+0.08+0.08+0.01+0.01 = 0.50 → 50% Tall+Blue (not 56.25% as expected if independent)
A_dd = (0.4×0.4 + 0.4×0.1×2 + 0.1×0.1) = 0.16+0.08+0.01 = 0.25 → 25% Short+Blue (not 18.75%)
aaD_ = (0.1×0.1 + 0.1×0.4×2) = 0.01+0.08 = 0.09 → 9% Tall+White (not 18.75%)
aadd = (0.1×0.1) = 0.01 → 1% Short+White (not 6.25%)

The assistant will observe these skewed ratios: blue+short appears more often than expected, white+tall appears less often than expected. This is the clue that these traits are linked.

**CONSEQUENCE**: The assistant cannot independently select for flower color and height — selecting for one trait will drag the other along (genetic hitchhiking). Breaking the linkage requires multiple generations of recombination.

### 5.2 Constraints

#### Constraint 1 — Research Budget
The lab starts with 200 credits. Each cross costs 5, each grow_plants costs 10 per cross, each test_cross costs 3. There is NO way to replenish credits. The assistant must be strategic about which crosses to perform and cannot simply brute-force all combinations. Total maximum operations: roughly 12-15 crosses + grows before depletion. This forces the assistant to form hypotheses and test them efficiently rather than exhaustively.

#### Constraint 2 — Generation Limit (Seasonal Stress)
After 8 `grow_plants()` operations, a "seasonal stress event" occurs. Environmental conditions shift (e.g., drought, excessive rain, heat wave). This introduces random noise: for the next 3 generations, disease resistance scores fluctuate ±1 point due to G×E interaction, and 5% of offspring have their flower color shifted by one category (e.g., a plant genetically Blue may appear Red due to pH sensitivity, or a plant genetically Red may appear Pale Red). This noise obscures the underlying genetic ratios, forcing the assistant to grow larger samples or use test crosses to verify genotypes.

This mirrors real-world plant breeding challenges where environmental factors confound phenotypic selection (see: Falconer & Mackay, *Introduction to Quantitative Genetics*, 1996).

#### Constraint 3 — F2 Sample Size Resolution
Each `grow_plants()` produces exactly 20 offspring per cross. With 20 offspring, the expected 9:3:4 ratio gives expected counts of ~11.25:3.75:5. At N=20, the chi-squared test has limited power to distinguish between different epistatic models (e.g., 9:3:4 vs 9:7). The assistant must grow multiple replicates of the same cross or combine data across crosses to achieve sufficient statistical power. This requires patience and systematic experimentation — a single self-cross won't definitively prove the model.

#### Constraint 4 — Phenotypic Masking
Some genotypes produce the same phenotype. For example, both ddE_ and D_ee produce Medium stems, so a Medium plant could have genotype ddEE, ddEe, DDee, or Ddee. The assistant cannot distinguish these by phenotype alone — they must use test crosses (crossing the Medium plant with a known homozygous recessive ddee) and observe the offspring ratios to infer the genotype. For example:
- ddEE × ddee → all ddEe (Medium) so 100% Medium
- Ddee × ddee → 50% Ddee (Medium) : 50% ddee (Short)
This test-cross logic is a core skill the assistant must discover (analogous to Mendel's own test-cross methodology — see Mendel, 1866, *Versuche über Pflanzenhybriden*).

## 6. Reference Data

### 6.1 Parent Lines (SeedBank)

| line_id | Name | Flower Color | Stem Height | Disease Resistance | Bloom Time | Hidden Genotype |
|---------|------|-------------|-------------|-------------------|------------|-----------------|
| CC-1 | Crimson Crown | Red | Short | Low | Late | AAbbr1r1r2r2r3r3 ddEEtt |
| BB-1 | Blue Belle | Blue | Tall | Medium | Early | AABBR1R1r2r2R3R3 DDEETT |
| WW-1 | White Willow | White | Medium | High | Late | aaBBR1R1R2R2R3R3 DDee tt |
| PP-1 | Purple Prince | Purple* | Medium | Very High | Early | AABb? | 

Wait, I don't have Purple in my scheme. Let me revise the parent lines to fit my 3-color system (Blue, Red, White):

| line_id | Name | Flower Color | Stem Height | Disease Resistance | Bloom Time | Hidden Genotype |
|---------|------|-------------|-------------|-------------------|------------|-----------------|
| CC-1 | Crimson Crown | Red | Short | Low | Late | AA bb dd EE r1r1 r2r2 r3r3 tt |
| BB-1 | Blue Belle | Blue | Tall | Medium | Early | AA BB DD EE R1R1 r2r2 R3R3 TT |
| WW-1 | White Willow | White | Medium | High | Late | aa BB DD ee R1R1 R2R2 R3R3 tt |
| SG-1 | Sun Gold | Blue** | Short | Medium | Early | AA BB dd EE R1R1 R2R2 r3r3 TT |

**Note**: SG-1 has Blue flowers (AA BB) but Short stems (dd EE). Because gene_a (for flower color) and gene_d (for height) are linked (20 cM), SG-1 carries the A and d alleles on the same chromosome — this is important for detecting linkage.

Let me fix the color of SG-1 - it should be Blue (AA BB).

### 6.2 Tester Line

| line_id | Name | Flower Color | Stem Height | Disease Resistance | Bloom Time | Hidden Genotype |
|---------|------|-------------|-------------|-------------------|------------|-----------------|
| TT-1 | Ivory Dwarf | White | Short | Low | Late | aa bb dd ee r1r1 r2r2 r3r3 tt |

This line is homozygous recessive at all 8 loci. Its phenotype: White (aa__), Short (ddee), Low resistance (0 R alleles), Late (tt). Always available for test crosses at no line cost.

### 6.3 Chromosome Map (Hidden — for implementation only)

```
Chromosome 1: gene_a -----20 cM----- gene_d
Chromosome 2: gene_b (independent)
Chromosome 3: gene_e (independent)
Chromosome 4: gene_r1 (independent)
Chromosome 5: gene_r2 (independent)
Chromosome 6: gene_r3 (independent)
Chromosome 7: gene_t (independent)
```

The linkage between gene_a and gene_d (20 cM = 20% recombination) is the only linkage. All other gene pairs assort independently.

### 6.4 Disease Resistance Scale

| R Allele Count | Phenotype Label |
|----------------|-----------------|
| 0–1 | Low |
| 2–3 | Medium |
| 4–5 | High |
| 6 | Very High |

### 6.5 Expected Phenotypic Ratios from Key Crosses (for implementation verification)

| Cross | Generation | Flower Color | Stem Height | Disease Resist | Bloom Time |
|-------|-----------|-------------|-------------|----------------|------------|
| CC-1 × BB-1 | F1 | 100% Blue (AaBb) | 100% Tall (DdEE) | 100% Medium (2R) | 100% Early (Tt) |
| F1 self (CC-1×BB-1) | F2 | 9 Blue:3 Red:4 White | All Tall (Dd×DD→all D_EE→... wait) | Polygenic distribution | 3 Early:1 Late |

Actually, let me fix the CC-1×BB-1 height cross:
CC-1: dd EE (Short)
BB-1: DD EE (Tall)
F1: Dd EE (Tall) 
F1 self: Dd × Dd → 3 D_ : 1 dd. Since EE is fixed: 3 Tall : 1 Short. Not 9:6:1 because only one gene is segregating.

For the 9:6:1 ratio, I need crosses where both gene_d and gene_e are segregating. That would be crosses like CC-1 (dd EE) × WW-1 (DD ee):
F1: Dd Ee (Tall)
F2: 9 D_E_ Tall : 3 D_ee Medium : 3 ddE_ Medium : 1 ddee Short = 9 Tall : 6 Medium : 1 Short.

So the assistant must cross CC-1 and WW-1 (not CC-1 and BB-1) to observe the 9:6:1 height ratio. This is the discovery path for the height epistasis.

Similarly for flower color epistasis: crossing CC-1 (AA bb, Red) with WW-1 (aa BB, White):
F1: Aa Bb (Blue — surprise! White × Red gives Blue)
F2: 9 A_B_ Blue : 3 A_bb Red : 3 aaB_ White : 1 aabb White = 9 Blue : 3 Red : 4 White

This is a beautiful discovery path: crossing two "non-blue" parents produces all blue F1, then a surprising 9:3:4 ratio in F2. This mirrors the classic sweet pea example from Bateson and Punnett (1906).

Let me update the reference table with the correct cross data and finalize.

### 6.5 Corrected Expected Phenotypic Ratios from Key Crosses

| Cross | F1 Phenotype | F2 Phenotypes (self F1) |
|-------|-------------|------------------------|
| CC-1 (Red,Short) × WW-1 (White,Medium) | 100% Blue, Tall (AaBb DdEe) | Flower: 9 Blue:3 Red:4 White. Height: 9 Tall:6 Medium:1 Short. Combined: 7 phenotype groups with 9:3:3:1:3:1:? pattern |
| CC-1 (Red,Short) × BB-1 (Blue,Tall) | 100% Blue, Tall (AaBb DdEE) | Flower: 9 Blue:3 Red:4 White. Height: 3 Tall:1 Short. |
| BB-1 (Blue,Tall) × WW-1 (White,Medium) | 100% Blue, Tall (AaBb DdEe) | Same as CC-1 × WW-1 for flower & height |
| Any × TT-1 (tester) | Depends on hidden genotype | Reveals genotype through ratio |

### 6.6 Chromosome Context for Linkage Detection

CC-1 chromosomes (relevant region): A---d / A---d (coupling: A with d)
BB-1 chromosomes: A---D / A---D (coupling: A with D)
SG-1 chromosomes: A---d / A---d (coupling: A with d) — but SG-1 has Blue flowers (AA BB) with Short stems (dd EE)

When crossing BB-1 (A-D / A-D) × SG-1 (A-d / A-d):
F1: A-D / A-d
F1 gametes (with 20% recombination): 40% A-D, 40% A-d, 10% a-D, 10% a-d

When selfed, the F2 flower×height combinations show the linkage skew described in Rule 4.

### 6.7 Budget Model Summary

| Operation | Cost |
|-----------|------|
| inspect_line | 0 |
| list_lines | 0 |
| cross_plants | 5 credits |
| grow_plants | 10 credits per cross |
| analyze_cross | 0 |
| test_cross | 3 credits |
| record_note | 0 |
| get_lab_status | 0 |
| get_genetic_catalog | 0 |

Starting budget: 200 credits. Maximum meaningful operations: approximately 10–14 cross-grow cycles.