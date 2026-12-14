"""Sample course: Generative AI for Education (MS ITL), with two exams that have planted gaps.

The lectures are condensed from Dr. Sohail Iqbal's slides for the course at
NUST-SEECS, one material per lecture, placed in the weeks of the lesson plan
(Week 9 is the mid-semester break, Week 17 has no slides). They are written for
demonstration and testing: each keeps the lecture's real points in fewer slides.

The mid-semester exam sits in Week 9, after Lecture 13 (Critical Thinking in
Curriculum), which is where the course's own exam notice puts it. It contains:
  Q1-Q3  sound questions
  Q4     needs Cohen's d with a pooled standard deviation, which no lecture teaches   (prerequisite gap)
  Q5     virtual learning assistants (Jill Watson, CS50 Duck), first taught in Week 11 (tested before taught)
  Q6     item response theory, absent from every lecture                              (no coverage)

The end-semester exam sits in Week 18, after all 21 lectures, and is laid out
like a conventional outcome-based (OBE) university paper: header, candidate
details, numbered instructions, a question-wise CLO and Bloom table, Part A and
Part B, and a CLO, Bloom level and marks column against every question. It contains:
  Q1(a), Q1(b), Q2(a), Q3, Q6(a), Q6(b)  sound questions
  Q1(c)  a recall question tagged CLO-3 at C5 (Evaluate)                (Bloom and CLO mismatch)
  Q2(b)  differential privacy, absent from every lecture                (no coverage)
  Q4     Gagne's nine events; Lecture 15 only names them                (mentioned, never explained)
  Q5     Bayes' theorem behind knowledge tracing                        (prerequisite gap)
"""

from __future__ import annotations

COURSE = {
    "code": "GAIE-801",
    "title": "Generative AI for Education",
    "term": "Fall 2026 · MS (ITL)",
    "assumed_prior": (
        "A bachelor's degree in any discipline and everyday use of computers and AI chat tools. "
        "No programming, statistics or probability theory is assumed."
    ),
}

CLOS = [
    {
        "code": "CLO-1",
        "description": (
            "Analyse the capabilities, limitations and pedagogical affordances of generative AI technologies, "
            "including large language models, image generation tools and conversational agents, in teaching "
            "and learning contexts."
        ),
        "bloom_level": "Analyze",
        "plo_code": "PLO-1",
    },
    {
        "code": "CLO-2",
        "description": (
            "Design AI-supported instructional materials, assessments and personalized learning experiences "
            "that use generative AI tools for curriculum development, content creation and student engagement."
        ),
        "bloom_level": "Create",
        "plo_code": "PLO-3",
    },
    {
        "code": "CLO-3",
        "description": (
            "Evaluate the ethical, privacy, bias and policy implications of adopting generative AI in "
            "educational settings, and recommend responsible practices for its use."
        ),
        "bloom_level": "Evaluate",
        "plo_code": "PLO-2",
    },
]

# A graduate course with higher-order outcomes: most marks should sit at Analyze or above.
RULES = {
    "require_clo": True,
    "bloom_alignment": "within_one",
    "max_lower_order_pct": 20,
    "min_higher_order_pct": 50,
    "require_all_clos_assessed": True,
    "expected_total_marks": None,  # the mid-semester and end-semester exams carry different totals
}

INSTRUCTOR = "Dr. Sohail Iqbal"

# Each slide: (title, [bullets], speaker_notes)
Slide = tuple[str, list[str], str]


def _title(name: str, number: int) -> Slide:
    return (name, ["Generative AI for Education, MS (ITL)", f"{INSTRUCTOR}, SEECS-NUST", f"Lecture {number}"], "")


LECTURES: list[dict] = [
    {
        "number": 1,
        "week": 1,
        "title": "Introduction to Generative AI in Education",
        "format": "pptx",
        "slides": [
            _title("Introduction to Generative AI in Education", 1),
            ("Why does generative AI matter?", [
                "Rapid adoption across industries.",
                "It is transforming teaching and learning.",
                "Demand for AI literacy is rising.",
                "It is the foundation for every later module in this course.",
            ], ""),
            ("What is generative AI?", [
                "AI that creates new content after learning patterns from large datasets.",
                "It generates text, images, audio, video and code.",
                "Examples: ChatGPT, Claude, Gemini and GitHub Copilot.",
            ], ""),
            ("The current GenAI tool landscape", [
                "General assistants such as ChatGPT, Claude and Gemini handle general tasks.",
                "Education tools such as Khanmigo and MagicSchool support teaching.",
                "Canva AI and Firefly make visual content; Copilot and Claude Code support programming.",
                "Ask first: what task am I trying to accomplish, and which tool suits it?",
            ], ""),
            ("Why GenAI matters for education", [
                "GenAI can shift education from content scarcity to content abundance.",
                "It can support teaching, deep learning, assessment, content creation and personalization.",
                "It also raises challenges for academic integrity, skill development, trust and privacy.",
            ], ""),
            ("Teaching in the age of generative AI", [
                "When the medium changes, teaching must change.",
                "Assessments should measure thinking, not AI usage.",
                "Design activities that ask students to question assumptions, evaluate perspectives, justify decisions and create original ideas.",
                "Use AI to push students beyond AI.",
            ], "Generative AI tools can reflect our failure of imagination, and that is when the real learning starts."),
            ("Limitations and risks", [
                "Hallucination: confidently generated false information.",
                "Bias: outputs may reflect biases in the training data.",
                "Privacy: sensitive information may be exposed.",
                "Overreliance: students may outsource their thinking.",
                "Fluent output is not the same as correct output.",
            ], ""),
            ("Responsible AI in education", [
                "AI should augment human learning, not replace it.",
                "Benefits: personalization, accessibility, efficiency and creativity.",
                "Responsibilities: verify outputs, protect privacy, maintain academic integrity and keep humans involved.",
            ], ""),
        ],
    },
    {
        "number": 2,
        "week": 1,
        "title": "Foundations of Gen-AI: Machine Learning",
        "format": "pptx",
        "slides": [
            _title("Foundations of Gen-AI: Machine Learning", 2),
            ("AI, ML, DL and GenAI", [
                "Artificial intelligence is the broad goal of machines that behave intelligently.",
                "Machine learning is AI that learns patterns from data.",
                "Deep learning is machine learning with many-layered neural networks.",
                "Generative AI is deep learning that creates new content.",
            ], ""),
            ("How generative AI works", [
                "Stage 1, training: the model learns patterns from a very large dataset.",
                "Stage 2, inference: the trained model generates new output from a prompt.",
            ], ""),
            ("Types of generative AI models", [
                "LLMs generate text, for example GPT, Claude and LLaMA.",
                "GANs generate images and video through two competing networks.",
                "Diffusion models generate images by removing noise step by step, for example DALL-E and Stable Diffusion.",
                "VAEs generate from a compressed representation of the data.",
            ], ""),
            ("Foundation models and LLMs", [
                "Foundation models are broad, multi-purpose base networks.",
                "LLMs are foundation models specialised for language.",
                "They are adapted to a specific domain by fine-tuning or by retrieving domain documents.",
            ], ""),
            ("Opportunities and challenges in education", [
                "Opportunities: personalized 24/7 tutoring, reduced teacher workload, instant differentiated content.",
                "Challenges: hallucinations and bias, student over-reliance and integrity, student data privacy.",
            ], ""),
            ("Assignment 1", [
                "Watch Sal Khan's TED talk, How AI Could Save (Not Destroy) Education.",
                "Find three important points and three flaws in the talk.",
                "Submit one handwritten page on Monday 14 September 2026.",
            ], ""),
        ],
    },
    {
        "number": 3,
        "week": 2,
        "title": "Evolution of Gen AI in Learning Technologies",
        "format": "pdf",
        "slides": [
            _title("Evolution of Gen AI in Learning Technologies", 3),
            ("Before AI: early learning technology", [
                "Learning technology began decades before any notion of intelligence.",
                "1960s to 80s: computer-assisted instruction.",
                "Fixed, linear drill-and-practice, the same for every student.",
            ]),
            ("The rise of adaptive learning systems", [
                "2000s to 2010s: software begins to respond to the individual learner.",
                "It tracks each student's progress and adjusts difficulty automatically.",
                "Recommendation engines, auto-grading and early chatbots follow.",
            ]),
            ("The deep learning breakthrough (2012+)", [
                "Neural networks scale up.",
                "Faster computing hardware (GPUs).",
                "Far larger training datasets.",
            ]),
            ("The birth of large language models", [
                "2017: the Transformer architecture is introduced.",
                "2018 to 2019: early GPT models show language can be learned at scale.",
                "2020: GPT-3 demonstrates fluent, human-like writing.",
                "2022: a conversational AI release puts generative AI in the hands of students and teachers almost overnight.",
            ]),
            ("Multimodal AI arrives (2023+)", [
                "Learning tools expand beyond text into images, audio and video.",
                "They generate and explain diagrams, produce narration and support video.",
            ]),
            ("From static software to conversational tutors", [
                "Then: fixed content, the same for every student, with one-way delivery.",
                "Now: content generated for each question, with two-way dialogue and instant feedback.",
                "What once needed a private tutor can now be offered to a whole classroom.",
            ]),
            ("Challenges that emerged", [
                "Academic integrity concerns grew as tools became more capable.",
                "Accuracy and bias issues surfaced as models scaled up.",
                "Equity gaps widened between well-resourced and under-resourced schools.",
            ]),
        ],
    },
    {
        "number": 4,
        "week": 2,
        "title": "Trends in AI for Learning (2026)",
        "format": "pdf",
        "slides": [
            _title("Trends in AI for Learning (2026)", 4),
            ("Student use is already normal", [
                "86% of students across 16 countries use AI in their studies.",
                "88% of students use generative AI for assessed work, up from 53% in one year.",
                "Sources: Digital Education Council 2025; HEPI 2025.",
            ]),
            ("Trend 1: AI literacy becomes compulsory", [
                "China: from 1 September 2025, Beijing schools give at least 8 hours of AI class a year, from age six.",
                "UAE: AI is a mandatory subject from kindergarten to Grade 12 in government schools from 2025-26.",
            ]),
            ("Trend 2: Estonia's AI Leap", [
                "The state licenses AI tools from OpenAI, Anthropic and Google.",
                "September 2025: 20,000 students and 3,000 teachers; 38,000 more students in 2026.",
                "Teacher training came first, tools second.",
            ]),
            ("Trend 3: South Korea's rollback", [
                "AI digital textbooks lost textbook status 4 months after launch.",
                "The share of eligible schools adopting them fell from 37% to 19%.",
                "Why: factual errors, glitches, privacy concerns and more teacher workload, not less.",
            ]),
            ("Trend 4: teachers are the bottleneck", [
                "60% of US K-12 teachers used AI tools in 2024-25.",
                "Teachers who use it weekly save 5.9 hours a week.",
                "85% of teachers feel unprepared for AI in class.",
            ]),
            ("Finland, Estonia and South Korea compared", [
                "Finland is guidance-led: national AI recommendations from EDUFI in March 2025.",
                "Estonia is tool-led: the state licenses tools and trains teachers first.",
                "South Korea was mandate-led: AI textbooks rolled out nationally, then reversed by law.",
            ]),
            ("What can Pakistan and NUST learn?", [
                "The National AI Policy 2025 targets one million AI professionals by 2030.",
                "Missing: AI literacy outcomes and classroom rules for schools.",
                "The cheapest first move is Finnish: guidance and literacy first, then tools.",
            ]),
        ],
    },
    {
        "number": 5,
        "week": 3,
        "title": "Foundations of Gen-AI: ML, NLP and Computer Vision",
        "format": "pptx",
        "slides": [
            _title("Foundations of Gen-AI: ML, NLP and Computer Vision", 5),
            ("Machine learning: the foundation layer", [
                "The old way: a programmer writes explicit rules for every case.",
                "The ML way: the system is shown examples and learns the pattern itself.",
            ], ""),
            ("Three ways machines learn", [
                "Supervised: learns from labelled examples, such as emails marked spam or not spam.",
                "Unsupervised: finds structure in unlabelled data on its own.",
                "Reinforcement: learns by trial and error, guided by reward.",
            ], ""),
            ("Neural networks and the deep learning shift", [
                "Simple units connected in layers, each passing signals forward.",
                "Deep means many layers stacked; each layer learns more abstract features.",
                "Early layers detect edges or common word pairs; deeper layers detect objects or meaning.",
            ], ""),
            ("NLP: teaching machines language", [
                "Natural language processing lets computers understand, interpret and generate human language.",
                "It is hard because the same words mean different things in different contexts.",
                "Three eras: rule-based, statistical and transformer-based.",
            ], "\"I saw her duck\": verb or noun? Only context tells you."),
            ("How an LLM is trained", [
                "Pre-training: predict the next token on a very large corpus of internet text.",
                "Supervised fine-tuning: train further on labelled data for a specific task.",
                "Chat assistants are then tuned further with human feedback.",
            ], ""),
            ("Traditional fine-tuning and PEFT", [
                "Traditional fine-tuning learns an update matrix for every weight: W' = W + ΔW.",
                "For GPT-3, ΔW would also hold 175 billion parameters.",
                "Parameter-efficient fine-tuning (PEFT) freezes the pretrained layers and trains only small task-specific layers.",
            ], ""),
            ("Computer vision: teaching machines to see", [
                "A computer never sees a cat; it sees a grid of numbers for pixel brightness and colour.",
                "Three eras: hand-crafted filters, convolutional networks (the 2012 ImageNet breakthrough) and vision transformers.",
            ], ""),
            ("Where it all converges: multimodal Gen-AI", [
                "Transformers now process text, images, audio and video through the same core mechanism.",
                "Tokens can represent words, image patches or sound snippets.",
                "One model can describe an image, or generate an image from words.",
            ], ""),
            ("Running LLMs locally", [
                "A distilled model such as DeepSeek 1.5B runs on a laptop with 8 GB of RAM.",
                "Nothing leaves the machine, but small models hallucinate facts more often.",
            ], "Homework: run the demo on your own laptop."),
        ],
    },
    {
        "number": 6,
        "week": 4,
        "title": "Generative AI and Adaptive Learning",
        "format": "pdf",
        "slides": [
            _title("Generative AI and Adaptive Learning", 6),
            ("What is adaptive learning?", [
                "A system that adjusts content, pacing and difficulty in real time, based on how each learner performs.",
                "Older versions used rule-based branching: if wrong, show an easier question.",
                "What is new is that generative AI can create the explanation, not just select one.",
            ]),
            ("The adaptive learning cycle", [
                "Diagnose: an initial assessment maps what the learner knows and where the gaps are.",
                "Model: the system tracks mastery of each granular skill.",
                "Generate: content or practice is created to target the gap.",
                "Adjust: every response updates the model, and the next content shifts.",
            ]),
            ("Strong evidence: AI tutoring at Harvard", [
                "Kestin and Miller (2025): an AI tutor gave twice the median learning gains of an active-learning physics class.",
                "194 undergraduates, randomly assigned, each serving as their own control.",
                "p < 10^-8: the result is essentially impossible to attribute to chance.",
            ]),
            ("The evidence is genuinely mixed", [
                "A K-12 review of 28 studies and about 4,600 students found an effect size of 0.68.",
                "Grade-10 physics in China: five weeks of AI homework feedback had a small, insignificant effect.",
                "Design quality, not the presence of AI, separates success from failure.",
            ]),
            ("Key concepts in plain terms", [
                "Knowledge tracing: the system's running estimate of what you have mastered, updated after every interaction.",
                "Scaffolding: structured support that narrows as competence grows.",
            ]),
            ("Concerns worth taking seriously", [
                "Metacognitive laziness: students let the AI do the thinking.",
                "Many students still treat AI tutors as an add-on, not as real instruction.",
                "Benefits assume reliable devices, internet and often a paid subscription.",
            ]),
        ],
    },
    {
        "number": 7,
        "week": 4,
        "title": "Intelligent Tutoring Systems",
        "format": "pdf",
        "slides": [
            _title("Intelligent Tutoring Systems", 7),
            ("Where ITS fits", [
                "Adaptive learning is the broad category: any system that adjusts content or pace to the learner.",
                "An intelligent tutoring system (ITS) is a specific architecture within it, dating to the 1970s.",
                "A generative-AI ITS keeps the architecture but generates its explanations.",
            ]),
            ("The four components of an ITS", [
                "Domain model: the subject matter, its facts, rules and skills, and how they relate.",
                "Student model: a running estimate of what this learner knows, does not know and is confused about.",
                "Tutoring model: the teaching strategy, such as when to hint and when to let a student struggle.",
                "Interface: how material is presented and how the learner responds.",
            ]),
            ("A fifty-year history", [
                "1970s: SCHOLAR and early rule-based, one-on-one computer tutors.",
                "1980s to 90s: Carnegie Mellon's Cognitive Tutors bring cognitive science to maths.",
                "1990s to 2010s: MATHia, ALEKS and AutoTutor scale to millions of students.",
                "2020s: large language models let an ITS generate explanations.",
            ]),
            ("How the tutoring model teaches", [
                "Hint sequences: an escalating ladder from a subtle nudge to a worked solution.",
                "Mastery learning: a student does not advance until a skill is shown repeatedly.",
                "Worked examples: show a solved problem before asking for one.",
                "Socratic questioning: guide the student towards the answer rather than stating it.",
            ]),
            ("Does it work? VanLehn's meta-analysis", [
                "VanLehn (2011) reviewed 28 evaluation studies from 1975 to 2010.",
                "Effect sizes in standard deviations: answer-based 0.30, substep-based 0.40, step-based ITS 0.76, human tutoring 0.79.",
                "Step-based tutoring systems nearly match human tutors.",
            ]),
            ("Real ITS you may recognise", [
                "MATHia: Carnegie Learning's maths tutor, descended from the Cognitive Tutor.",
                "ALEKS: maps a subject as a graph of prerequisite skills.",
                "AutoTutor: conversational tutoring in natural language.",
                "Khanmigo: a generative-AI, Socratic-style tutor built on GPT-4.",
            ]),
            ("Where ITS still falls short", [
                "Authoring cost: building a good domain model for a new subject is slow and expensive.",
                "Cold start: with little data on a new learner, early personalization is mostly guesswork.",
                "Narrow domains: ITS work best in well-structured subjects like maths.",
                "No substitute for rapport: human tutors read emotion and motivation.",
            ]),
        ],
    },
    {
        "number": 8,
        "week": 5,
        "title": "Educational Data Mining and Learning Analytics",
        "format": "pdf",
        "slides": [
            _title("Educational Data Mining and Learning Analytics", 8),
            ("What is educational data mining?", [
                "Methods for exploring the unique data that comes from educational settings.",
                "Used to understand students and the settings in which they learn.",
                "The engine room behind adaptive learning and ITS student models.",
            ]),
            ("Baker and Yacef's five categories of EDM", [
                "Prediction: estimate an unknown variable, such as a grade or dropout risk, from known ones.",
                "Clustering: group students or behaviours that are naturally similar.",
                "Relationship mining: discover which variables occur together.",
                "Discovery with models: use one model's output inside another analysis.",
                "Distillation for human judgment: summarise logs so a teacher can act.",
            ]),
            ("Bayesian Knowledge Tracing", [
                "Predicts the probability that a student has mastered a specific skill.",
                "Updates after every attempt, combining the prior mastery estimate with whether the latest answer was correct.",
                "It is how an ITS student model works in practice.",
            ]),
            ("Case study: early warning and dropout prediction", [
                "Large online and blended courses see many students disengage before completion.",
                "Combine login frequency, assignment timeliness and forum activity into one risk score.",
                "The output is a weekly red, amber or green flag for each student.",
            ]),
            ("Four types of analytics", [
                "Descriptive: what happened? For example, a weekly login summary.",
                "Diagnostic: why did it happen? For example, a drop in forum activity.",
                "Predictive: what will happen? For example, the risk of failing the course.",
                "Prescriptive: what should we do? For example, suggest next resources.",
            ]),
            ("The learning analytics process", [
                "Data, then metrics, then analysis, then insight, then action.",
                "Every digital learning interaction can become data: LMS logs, quizzes, attendance and forums.",
            ]),
            ("EDM and learning analytics side by side", [
                "EDM emphasises automated discovery; its typical output is a trained model.",
                "Learning analytics emphasises human-facing dashboards and action.",
                "EDM is the engine; learning analytics is the dashboard.",
            ]),
            ("Challenges and ethics", [
                "Privacy: interaction logs can identify a student even without a name.",
                "Proxy bias: variables that track demographics can encode race or class into a risk score.",
                "Self-fulfilling labels: a student flagged at risk may be treated differently.",
            ]),
            ("Class project", [
                "Groups of 2 to 3 people.",
                "Propose an idea with a literature review, the gap, and what you will deliver.",
                "Deadline: 19 October 2026.",
            ]),
        ],
    },
    {
        "number": 9,
        "week": 6,
        "title": "Gen AI and Personalized Learning",
        "format": "pdf",
        "slides": [
            _title("Gen AI and Personalized Learning", 9),
            ("The one-size-fits-all classroom", [
                "One teacher, one lesson, one pace, one assessment.",
                "Same instruction does not guarantee equal learning.",
            ]),
            ("Are all learners the same?", [
                "Learners differ in prior knowledge, pace, interests and accessibility needs.",
                "Struggling students fall behind; advanced students disengage; misconceptions go unseen.",
            ]),
            ("How generative AI can help", [
                "Explain a difficult concept at several levels.",
                "Generate examples relevant to students' interests.",
                "Create differentiated quizzes and practice questions.",
                "Give formative feedback and suggest revision activities.",
            ]),
            ("The personalization loop", [
                "Assess: find out what the learner knows now.",
                "Adapt: change the explanation, pace or difficulty.",
                "Practice: give targeted exercises at the right level.",
                "Feedback: say what to improve, then repeat the cycle.",
            ]),
            ("AI as a personal tutor", [
                "Explains concepts at beginner, intermediate and advanced levels.",
                "Provides hints instead of immediately revealing answers.",
                "Example prompt: Act as my AI tutor. Teach me gradient descent step by step and ask a question after each concept.",
            ]),
            ("Personalized assessment and practice", [
                "Generate quizzes at different difficulty levels.",
                "Create more questions based on a student's mistakes.",
                "If a student keeps confusing precision and recall, generate targeted exercises on classification metrics.",
            ]),
            ("The teacher as learning designer", [
                "Design activities for different learning needs.",
                "Use AI to reduce repetitive preparation.",
                "Verify AI content and protect student privacy; the teacher stays at the centre.",
            ]),
        ],
    },
    {
        "number": 10,
        "week": 6,
        "title": "Recommendation Systems in Education",
        "format": "pptx",
        "slides": [
            _title("Recommendation Systems in Education", 10),
            ("What is a recommendation system?", [
                "A system that ranks or suggests items likely to be useful to a user.",
                "Inputs: learner characteristics, past interactions, resource information.",
                "Outputs: ranked resources, activities or courses.",
            ], "Example: recommending a Python tutorial after a student struggles with loops."),
            ("Personalized learning and recommendation", [
                "Personalized learning is the broader educational approach.",
                "A recommendation system is one mechanism for supporting it.",
            ], ""),
            ("Content-based filtering", [
                "Recommend resources similar to those a learner found useful before.",
                "Resources are described by features such as topic, difficulty and format.",
                "Limitation: recommendations can become too similar.",
            ], ""),
            ("Collaborative filtering", [
                "Use patterns across many learners' interactions.",
                "User-based: find learners with similar histories. Item-based: find resources used together.",
                "Limitation: sparse data, and new users or items.",
            ], ""),
            ("Hybrid recommenders", [
                "Combine content-based and collaborative filtering.",
                "Use resource features when history is limited, and collaborative patterns when there is enough data.",
            ], ""),
            ("Knowledge-aware recommendations", [
                "Recommend resources by prerequisite knowledge and mastery.",
                "Avoid recommending advanced content before essential prerequisites.",
            ], ""),
            ("The cold-start problem", [
                "New student: little or no interaction history.",
                "New resource: no ratings or usage history.",
                "Solutions: onboarding questions, course metadata and diagnostic quizzes.",
            ], ""),
            ("Evaluating recommendation quality", [
                "Precision: how many recommended items are relevant?",
                "Recall: how many relevant items were retrieved?",
                "Click-through rate alone is not enough; look at mastery, retention and completion.",
            ], ""),
            ("Ethical challenges", [
                "Privacy and consent.",
                "Bias and unequal representation.",
                "Filter bubbles and reduced exposure to diverse material.",
                "Transparency, student autonomy and teacher oversight.",
            ], ""),
        ],
    },
    {
        "number": 11,
        "week": 7,
        "title": "AI in Research: Opportunities, Risks and Careers",
        "format": "pptx",
        "slides": [
            _title("AI in Research: Opportunities, Risks and Careers", 11),
            ("AI across the research workflow", [
                "Ask: sharpen the question. Review: scan papers faster.",
                "Analyze: draft analysis code. Write: edit and polish text.",
                "AI speeds up the work. Judgment stays human.",
            ], ""),
            ("Threats to research integrity", [
                "Hallucinations: fabricated citations and facts remain common.",
                "Bias and narrowing: models steer researchers toward incremental, verifiable questions.",
                "Reproducibility: agents can introduce subtle flaws such as data leakage.",
                "Peer review strain: submissions are rising sharply.",
            ], ""),
            ("Why AI results are hard to rerun", [
                "Language models sample each next word from a probability distribution.",
                "Unless the temperature is zero and a fixed seed is used, the same prompt can give different conclusions.",
                "Hosted models are updated or retired by their providers, often without notice.",
            ], ""),
            ("Deskilling and epistemic risks", [
                "The researcher shifts from creator to curator and auditor.",
                "Junior researchers and entry-level roles are most affected.",
                "Nearly half of the time saved is spent validating AI outputs.",
            ], ""),
            ("Safeguards for integrity", [
                "Verify every citation.",
                "Disclose how AI was used.",
                "Protect confidential data.",
                "Follow journal and funder rules.",
            ], ""),
            ("Research tools in 2026", [
                "Perplexity for cited answers and Elicit for literature reviews.",
                "Consensus for evidence checks and NotebookLM for your own sources.",
            ], "Be ready for project proposal presentations tomorrow."),
        ],
    },
    {
        "number": 12,
        "week": 7,
        "title": "Reimagining Curriculum with Gen-AI",
        "format": "pdf",
        "slides": [
            _title("Reimagining Curriculum with Gen-AI", 12),
            ("Why curriculum, and why now", [
                "37% of lower secondary teachers used AI in 2024.",
                "57% agree AI helps write lesson plans; 72% worry students pass off AI work as their own.",
                "Source: OECD Digital Education Outlook 2026.",
            ]),
            ("Two trials, two opposite results", [
                "Turkey (Bastani et al., PNAS): nearly 1,000 high-school students practised maths with GPT-4.",
                "GPT Base, an unrestricted chatbot, raised practice scores by 48% but later exam scores fell by 17%.",
                "GPT Tutor, which gave hints, raised practice scores by 127% and avoided the exam drop.",
                "Nigeria: six weeks of teacher-led Copilot sessions in nine schools gave a gain of 0.3 SD.",
            ]),
            ("The central message", [
                "How Gen-AI is designed and used matters more than whether it is used at all.",
                "Finishing a task with AI does not guarantee learning.",
                "Offloading thinking can cause metacognitive laziness.",
            ]),
            ("Four levers of curriculum", [
                "Goals: why teach this?",
                "Content: what do students need to know?",
                "Pedagogy: how do they learn it?",
                "Assessment: how do we know they learned?",
            ]),
            ("Goals: UNESCO AI competency frameworks", [
                "Students (4): human-centred mindset, ethics of AI, AI techniques and applications, AI system design.",
                "Teachers (5): human-centred mindset, ethics of AI, AI foundations and applications, AI pedagogy, AI for professional development.",
            ]),
            ("Pedagogy: tutor, not answer machine", [
                "Students attempt the task first.",
                "AI gives hints before answers.",
                "Students restate results in their own words.",
                "A short reflection closes every session.",
            ]),
            ("Assessment: label every task", [
                "Level 1, No AI: builds foundations, done in class.",
                "Level 2, AI-assisted: allowed for named steps, and disclosed.",
                "Level 3, AI-integrated: AI is part of the task; grade the process.",
            ]),
            ("A five-step redesign process", [
                "Audit: what can AI already do?",
                "Redefine: higher-order outcomes.",
                "Redesign: tasks that show process.",
                "Set rules: label each task by AI level.",
                "Evaluate: check learning without AI.",
            ]),
        ],
    },
    {
        "number": 13,
        "week": 8,
        "title": "Critical Thinking in Curriculum in the Post Gen-AI Era",
        "format": "pdf",
        "slides": [
            _title("Critical Thinking in Curriculum in the Post Gen-AI Era", 13),
            ("What is critical thinking?", [
                "Purposeful, reflective judgment about what to believe or do.",
                "Six skills: interpretation, analysis, evaluation, inference, explanation and self-regulation.",
                "Source: Facione, APA Delphi consensus (1990).",
            ]),
            ("Why it matters with Gen-AI", [
                "Students who cannot evaluate AI outputs may accept hallucinations as facts.",
                "They may outsource reasoning and lose the ability to solve problems alone.",
                "They may spread misinformation or weak arguments.",
            ]),
            ("Ways of critical thinking", [
                "Look for exceptions: black swans overturned 'all swans are white'.",
                "Always look for evidence, and be ready to change your mind.",
                "Consider alternative explanations.",
                "Correlation does not necessarily mean causation.",
            ]),
            ("What recent studies report", [
                "Microsoft and CMU, 319 workers: more confidence in AI, less critical effort.",
                "MIT Media Lab, 54 participants: AI essay writers showed the weakest brain connectivity.",
                "Treat it as a warning, not a verdict: surveys cannot prove cause.",
            ]),
            ("Four design principles", [
                "Think first: attempt before asking AI.",
                "Show reasoning: explain steps in your own words.",
                "Audit the AI: check claims and sources.",
                "Practise AI-free: keep some unaided work.",
            ]),
            ("Routine 1: Predict, Ask, Explain", [
                "Predict the answer without AI, then ask AI the same question.",
                "Compare the two answers and explain who is right, and why.",
                "Trains evaluation and self-regulation.",
            ]),
            ("Routine 2: Audit the answer", [
                "Give students an AI answer with planted errors.",
                "Mark each claim verified, doubtful or wrong, and check doubtful claims in sources.",
                "Trains analysis and evaluation.",
            ]),
            ("Routine 3: Argue both sides", [
                "State your position, ask AI for the strongest opposing case, and rebut it in your own words.",
                "Trains inference and explanation.",
            ]),
            ("Mid-semester exam", [
                "All topics up to Critical Thinking in Curriculum, plus assigned readings and videos.",
                "Maximum time allowed is two hours; about 20 minutes per question.",
                "If information seems missing, write your assumption and proceed.",
            ]),
        ],
    },
    {
        "number": 14,
        "week": 10,
        "title": "Generative AI for Teaching and Learning",
        "format": "pdf",
        "slides": [
            _title("Generative AI for Teaching and Learning", 14),
            ("Where AI helps in teaching", [
                "Plan: lessons and pacing.",
                "Create: examples and quizzes.",
                "Support: different learner needs.",
                "Respond: draft feedback.",
            ]),
            ("Writing a good prompt", [
                "Say who the audience is, state the learning goal, set the format and length.",
                "Add limits, then review the output.",
                "Example: Act as a physics teacher. Write five practice questions on Newton's second law for Grade 9, with worked answers.",
            ]),
            ("Protecting academic integrity", [
                "State clear AI rules for each task.",
                "Ask students to disclose their use.",
                "Assess process, not only the product.",
                "Add oral or in-class checks.",
            ]),
            ("A teacher's routine", [
                "Draft with AI.",
                "Verify facts and sources.",
                "Adapt to your class.",
                "Disclose and reflect.",
            ]),
            ("Learning with AI: four steps", [
                "Intelligent laziness: delegate routine work, keep judgment calls.",
                "The intelligent hill: prompt with care; AI is probabilistic, not a calculator.",
                "The intelligent gym: struggle with the idea first, then use AI as a spotter.",
                "The intelligent fool: ask basic questions freely.",
            ]),
            ("Four levels of prompting", [
                "One-shot: give one clear example.",
                "Few-shot: give three or more.",
                "Chain of thought: show the steps.",
                "Agents: delegate complex work.",
            ]),
            ("A study routine with AI", [
                "Try the problem on your own first.",
                "Ask AI to check or challenge you.",
                "Request quizzes at rising difficulty.",
                "Verify facts, then explain it back.",
            ]),
        ],
    },
    {
        "number": 15,
        "week": 10,
        "title": "Introduction to Instructional Design with Gen-AI",
        "format": "pdf",
        "slides": [
            _title("Introduction to Instructional Design with Gen-AI", 15),
            ("What is instructional design?", [
                "The systematic process of creating learning experiences that help people reach clear goals.",
                "Systematic, learner-centred and evidence-based.",
                "Good content is not the same as good learning.",
            ]),
            ("Three learning theories", [
                "Behaviorism: learning through practice and feedback.",
                "Cognitivism: learning as organising information in the mind.",
                "Constructivism: learners build knowledge from experience.",
            ]),
            ("The ADDIE model", [
                "Analyze, Design, Develop, Implement, Evaluate.",
                "A flexible cycle: results from each phase feed back into the others.",
                "Analyze: who the learners are, what the gap is, and what the limits are.",
                "Design: set objectives, plan assessments, sequence activities from simple to complex.",
            ]),
            ("Evaluate with Kirkpatrick's four levels", [
                "Reaction: did learners find it useful?",
                "Learning: did they gain knowledge or skills?",
                "Behavior: do they apply it in class or on the job?",
                "Results: did outcomes that matter improve?",
            ]),
            ("Bloom's taxonomy (revised)", [
                "Remember, Understand, Apply, Analyze, Evaluate, Create.",
                "Verbs: list and define; explain; solve; compare; judge and critique; design and build.",
            ]),
            ("Writing learning objectives: ABCD", [
                "Audience: who is learning.",
                "Behavior: what they will do, using a verb.",
                "Condition: under what circumstances.",
                "Degree: to what standard.",
            ]),
            ("Other models worth knowing", [
                "SAM: iterative design with rapid prototypes.",
                "Backward design: start from results, then evidence, then lessons.",
                "Gagne's 9 events: nine steps that structure a lesson.",
            ]),
            ("Best practices and common mistakes", [
                "Do: start with learner needs; align goals, activities and tests; pilot before launch.",
                "Avoid: dumping content on slides, testing what you never taught, skipping evaluation.",
            ]),
        ],
    },
    {
        "number": 16,
        "week": 11,
        "title": "AI Chatbots and Virtual Learning Assistants",
        "format": "pdf",
        "slides": [
            _title("AI Chatbots and Virtual Learning Assistants", 16),
            ("Two terms, one spectrum", [
                "Chatbot: software that holds a conversation in text or voice.",
                "Virtual learning assistant: a chatbot with a teaching job, which knows the course and supports learning goals.",
            ]),
            ("Three generations of chatbots", [
                "Rules: scripted answers to fixed questions.",
                "Retrieval: finds answers in approved course material.",
                "Generative: writes new answers with a large language model.",
            ]),
            ("Case: Pounce at Georgia State", [
                "Admissions texting cut summer melt by 21.4% in a study of about 7,500 admitted students.",
                "Summer melt: admitted students who never show up in the fall.",
            ]),
            ("Case: Jill Watson at Georgia Tech", [
                "Jill Watson answered 78.7% of questions correctly; OpenAI's Assistant answered 30.7%.",
                "Limit: it uses only validated course material.",
                "Verify: it checks each answer before sending it.",
                "Abstain: it stays quiet when evidence is thin.",
            ]),
            ("Case: CS50's Duck at Harvard", [
                "Guide: it nudges students instead of giving code.",
                "Screen: every reply is checked before students see it.",
                "Limit: a heart system caps questions, yet it still gives away code up to a quarter of the time.",
            ]),
            ("What the successes share", [
                "Grounded: answers drawn from course material.",
                "Guiding: hints, not answers.",
                "Limited: caps and checks on every reply.",
                "Connected: hard cases handed to people.",
            ]),
            ("How to evaluate a chatbot", [
                "Accuracy: are answers correct and safe?",
                "Learning: do grades and skills improve?",
                "Use: who uses it, and when?",
                "Equity: who is left out?",
            ]),
        ],
    },
    {
        "number": 17,
        "week": 12,
        "title": "AI for Student Assessment and Automated Feedback",
        "format": "pdf",
        "slides": [
            _title("AI for Student Assessment and Automated Feedback", 17),
            ("Qualities of useful feedback", [
                "Specific to the student's work.",
                "Linked to the stated criteria.",
                "Clear next steps to improve.",
                "Timely and supportive in tone.",
            ]),
            ("Rubric-based feedback workflow", [
                "Write a clear, criterion-based rubric.",
                "Give AI the task, the rubric and the student's work.",
                "Ask for comments on each criterion.",
                "The teacher reviews and edits before release.",
            ]),
            ("A feedback prompt example", [
                "Act as a marker. Using this rubric, give two strengths and two next steps for the essay below. Do not assign a grade.",
                "Role, criteria, format and limits are all stated.",
            ]),
            ("Automated scoring", [
                "Works well: objective items, short factual answers, checklist criteria.",
                "Needs care: essays, creative work and high-stakes grades.",
            ]),
            ("Limits of AI feedback", [
                "Generic or inaccurate comments.",
                "Scores that change when rerun.",
                "Bias toward certain writing styles.",
                "Students over-trust the output.",
            ]),
            ("Keeping humans in the loop", [
                "AI drafts, the teacher decides.",
                "Spot-check a sample of outputs.",
                "Final grades are always human.",
                "Remove names and IDs, and record how AI was used.",
            ]),
        ],
    },
    {
        "number": 18,
        "week": 13,
        "title": "Predictive Analytics for Student Performance and Retention",
        "format": "pdf",
        "slides": [
            _title("Predictive Analytics for Student Performance and Retention", 18),
            ("What is predictive analytics?", [
                "Using past learner data to estimate future outcomes.",
                "Example output: a risk score from 0 to 1 for each student.",
                "Performance is course level; retention is programme level.",
            ]),
            ("The prediction pipeline", [
                "Collect data from the LMS and student records.",
                "Prepare features: clean, combine, encode.",
                "Train a model on past cohorts, then validate it on unseen students.",
                "Act and monitor: intervene and retrain.",
            ]),
            ("Common prediction models", [
                "Logistic regression: simple and explainable.",
                "Decision tree: readable if-then rules.",
                "Random forest: stable on mixed data.",
                "Gradient boosting: strong on tabular data.",
            ]),
            ("Measuring model quality", [
                "Recall: did we catch the at-risk students?",
                "Precision: are our alerts correct?",
                "AUC: does the model rank risk well?",
                "Accuracy is misleading if few students drop out.",
            ]),
            ("From prediction to action", [
                "High risk: an advisor contacts the student this week.",
                "Medium risk: an automated nudge with resources.",
                "Low risk: keep monitoring each week.",
            ]),
            ("Risks to manage", [
                "Bias: groups may be flagged unfairly.",
                "Privacy: collect only what you need.",
                "Labels: at-risk tags can stick.",
                "Transparency: explain why a student is flagged.",
            ]),
        ],
    },
    {
        "number": 19,
        "week": 14,
        "title": "Ethical Issues and Responsible AI",
        "format": "pdf",
        "slides": [
            _title("Ethical Issues and Responsible AI", 19),
            ("Key ethical issues", [
                "Bias and fairness, data privacy and transparency.",
                "Accountability, academic integrity and equitable access.",
            ]),
            ("Where bias enters", [
                "Training data: past data mirrors past inequity.",
                "Model design: labels and features are choices.",
                "Real-world use: some groups get less benefit.",
            ]),
            ("Two real cases", [
                "England, 2020: an exam grading algorithm downgraded many grades and was dropped.",
                "AI text detectors flagged non-native writers more often (Liang et al., 2023).",
            ]),
            ("Privacy principles", [
                "Data minimization: collect only what you need.",
                "Purpose limitation: use data only as stated.",
                "Consent and notice: tell people and ask first.",
                "Security and deletion: protect it, and delete it on time.",
            ]),
            ("A responsible AI checklist", [
                "Define the purpose: why use AI at all?",
                "Audit data for bias: compare results by group.",
                "Protect privacy: minimize, secure, delete.",
                "Keep humans in charge: staff can override.",
                "Monitor and review as the data shifts.",
            ]),
            ("Guiding frameworks", [
                "UNESCO (2021): global recommendation on the ethics of AI.",
                "EU AI Act: education uses can be high-risk.",
                "Your institution's local AI use policy.",
            ]),
        ],
    },
    {
        "number": 20,
        "week": 15,
        "title": "Policy and AI Governance",
        "format": "pdf",
        "slides": [
            _title("Policy and AI Governance", 20),
            ("Policy and governance", [
                "Policy is the rules: what is allowed, what is not, and why.",
                "Governance is the system: who decides, who checks, and who acts when it fails.",
                "A policy without governance stays on paper.",
            ]),
            ("Four pillars of AI governance", [
                "Principles: shared values such as fairness.",
                "Rules: policies, laws and standards.",
                "Roles: named owners for each duty.",
                "Oversight: audits, reports and review.",
            ]),
            ("A risk-based approach", [
                "Unacceptable: emotion recognition in classrooms.",
                "High: admissions and grading tools.",
                "Limited: chatbots that must disclose they are AI.",
                "Minimal: spell-checkers. The EU AI Act sorts systems by risk.",
            ]),
            ("NIST AI Risk Management Framework", [
                "Govern: build a culture of risk management.",
                "Map: understand the context and impacts.",
                "Measure: test and track the risks.",
                "Manage: act on risks by priority.",
            ]),
            ("Roles in an institution", [
                "Leadership owns the policy; an AI committee approves tools; a data officer checks privacy.",
                "Teachers report problems; students give feedback and appeal.",
            ]),
            ("The governance cycle", [
                "Draft, consult, approve, implement, review.",
                "Start small, document, and keep reviewing.",
            ]),
        ],
    },
    {
        "number": 21,
        "week": 16,
        "title": "Gen AI for Educational Leadership",
        "format": "pdf",
        "slides": [
            _title("Gen AI for Educational Leadership", 21),
            ("The guidance gap", [
                "34% of teachers have received no guidance on using AI; 48% only informal guidance.",
                "80% of US provosts report no comprehensive AI policy.",
            ]),
            ("The 5 C's of AI leadership", [
                "Catalysts for innovation and curators of GAI technologies.",
                "Champions of its benefits and cultivators of a culture of experimentation.",
                "Connectors fostering collaboration (Ghamrawi, Shal and Ghamrawi, 2025).",
            ]),
            ("CRAFT: an AI readiness check", [
                "Culture: is experimenting encouraged?",
                "Rules: are expectations written down?",
                "Access: who gets which tools?",
                "Familiarity and trust: do staff understand AI, and trust the process?",
            ]),
            ("A first-90-days action plan", [
                "Set a vision anchored in learning goals.",
                "Publish clear guardrails on privacy and integrity.",
                "Pilot with a few willing teachers.",
                "Train continuously, then review the evidence and adjust.",
            ]),
            ("NUST GenAI guidelines: classify information first", [
                "Public, internal, confidential and restricted.",
                "Only public and approved internal information goes into GenAI tools.",
                "Choose tools with clear retention terms and no training on your inputs.",
            ]),
            ("NUST rules for students", [
                "Follow each instructor's AI rules.",
                "Declare where and how AI was used.",
                "Keep your own thinking dominant; unauthorized use can be plagiarism.",
            ]),
        ],
    },
]

# PDF lectures have no speaker notes; give every slide the same three-part shape.
for _lec in LECTURES:
    _lec["slides"] = [s if len(s) == 3 else (s[0], s[1], "") for s in _lec["slides"]]

# A second material for Lecture 7: an auto-caption style transcript of the class.
TRANSCRIPT = {
    "number": 7,
    "week": 4,
    "title": "Intelligent Tutoring Systems (class recording transcript)",
    "cues": [
        (5, "Okay, so last time we talked about adaptive learning. Today we look at one specific kind, the intelligent tutoring system."),
        (16, "Remember the four parts: what is being taught, what the student knows, how to teach it, and the screen the student sees."),
        (30, "The student model is the heart of it. If it thinks you have mastered something you have not, everything after that goes wrong."),
        (46, "Now the evidence. VanLehn looked at twenty-eight studies, and step-based tutors came out almost level with human tutors."),
        (62, "A student asked whether that means we can replace tutors. No. The tutors in those studies were working on very structured maths problems."),
        (79, "Let me tell you about something that is not on the slides: Bloom's two sigma problem, from 1984."),
        (93, "Bloom found that students tutored one to one did about two standard deviations better than students taught in a normal class."),
        (108, "The question ever since has been how to get close to that without a tutor for every child. ITS is one answer."),
        (124, "That is not on the slides, but you should know the idea of the two sigma problem."),
        (138, "Next week: educational data mining, which is where the student model gets its data."),
    ],
}

# Mid-semester exam. The instructions follow the course's own exam notice in Lecture 13.
PAPER = {
    "title": "Mid-Semester Exam",
    "assessment_type": "midterm",
    "week": 9,
    "total_marks": 30,
    "time_allowed": "2 hours",
    "instruction_list": [
        "Attempt all questions. Understanding the questions is part of the exam.",
        "Ideal time for each question is about 20 minutes. Maximum time allowed is two hours.",
        "If you feel some information is missing, write your assumption and proceed.",
        "Anyone found cheating, using unfair means or helping others cheat will have the paper cancelled.",
    ],
    "questions": [
        {"label": "Q1", "marks": 5, "clo": "CLO-1",
         "text": "Analyse how the four components of an intelligent tutoring system work together when a student working in MATHia asks for a hint on an algebra step."},
        {"label": "Q2", "marks": 5, "clo": "CLO-3",
         "text": "Bastani et al. found that an unrestricted chatbot raised students' practice scores but lowered their later exam scores, while a hint-giving GPT Tutor avoided the drop. Evaluate what this implies for how a university should let students use generative AI in a mathematics course."},
        {"label": "Q3", "marks": 5, "clo": "CLO-1",
         "text": "An LMS shows that a student's logins, submissions and quiz scores have all fallen for three weeks. Analyse which of Baker and Yacef's categories of educational data mining an early warning system uses here, and which of the four types of learning analytics its red, amber or green flag represents."},
        {"label": "Q4", "marks": 5, "clo": "CLO-1",
         "text": "VanLehn (2011) reports effect sizes of 0.76 for step-based tutoring systems and 0.79 for human tutoring. Using Cohen's d with a pooled standard deviation, calculate the effect size for a class whose mean rose from 62 to 70 with standard deviations of 10 and 12, and analyse how it compares with VanLehn's figures."},
        {"label": "Q5", "marks": 5, "clo": "CLO-2",
         "text": "Design a virtual learning assistant that answers this course's questions at any hour. Using the Jill Watson and CS50 Duck cases, state what it should be grounded in, how it should guide students rather than hand over answers, and what it must never do."},
        {"label": "Q6", "marks": 5, "clo": "CLO-3",
         "text": "Evaluate whether item response theory gives a fairer estimate of student ability than raw percentage scores on an AI-generated quiz, using the three-parameter logistic model."},
    ],
}  # fmt: skip
PAPER["instructions"] = "\n".join(PAPER["instruction_list"])

# Ground-truth labels: what a careful human reviewer marks on each question. Written by the
# project team (not by faculty), and exported to data/labels.csv by `python -m lectrace.sample.dataset`.
# The evaluation harness scores both systems against them.
#
#   flag          the question has a planted gap and should be flagged
#   gap           which planted gap: coverage | timing | prerequisite | bloom_clo | "" (none)
#   coverage      is its main topic in the lectures: found | mentioned_only | not_found
#   before_exam   was that topic first taught before the exam week: yes | no | n/a (topic not found)
#   prerequisites is the background it needs in the lectures: found | not_found | n/a
#   bloom         the Bloom level the wording actually asks for
#   clo           the course learning outcome the question actually assesses
def _ok(bloom: str, clo: str) -> dict:
    return {"flag": False, "gap": "", "coverage": "found", "before_exam": "yes", "prerequisites": "found",
            "bloom": bloom, "clo": clo, "reason": ""}  # fmt: skip


GOLD = {
    "Q1": _ok("Analyze", "CLO-1"),
    "Q2": _ok("Evaluate", "CLO-3"),
    "Q3": _ok("Analyze", "CLO-1"),
    "Q4": {"flag": True, "gap": "prerequisite", "coverage": "found", "before_exam": "yes", "prerequisites": "not_found",
           "bloom": "Analyze", "clo": "CLO-1",
           "reason": "No lecture explains Cohen's d or the pooled standard deviation; VanLehn's effect sizes are only quoted (Lecture 7, Week 4)."},
    "Q5": {"flag": True, "gap": "timing", "coverage": "found", "before_exam": "no", "prerequisites": "found",
           "bloom": "Create", "clo": "CLO-2",
           "reason": "Virtual learning assistants (Jill Watson, CS50 Duck) first appear in Lecture 16, Week 11; the exam is in Week 9."},
    "Q6": {"flag": True, "gap": "coverage", "coverage": "not_found", "before_exam": "n/a", "prerequisites": "n/a",
           "bloom": "Evaluate", "clo": "CLO-3",
           "reason": "No evidence of item response theory or the three-parameter logistic model in any lecture."},
}  # fmt: skip

# The header of every sample paper.
INSTITUTION = "National University of Sciences and Technology (NUST)"
DEPARTMENT = "School of Electrical Engineering and Computer Science (SEECS)"

# Each part: (letter, text, marks, CLO, Bloom tag). A question with parts has a short stem.
FINAL = {
    "title": "End-Semester Exam",
    "assessment_type": "final",
    "week": 18,
    "total_marks": 40,
    "time_allowed": "3 hours",
    "instruction_list": [
        "There are six questions on this paper, in two parts. Attempt all questions.",
        "Marks, the course learning outcome (CLO) and the Bloom level are shown against every question.",
        "Be precise: vague answers such as \"AI helps students\" earn no marks, and invented facts lose marks.",
        "Time allowed: 3 hours. Closed book.",
    ],
    "sections": [
        {
            "title": "Part A: Short questions",
            "marks": 16,
            "questions": [
                {"label": "Q1", "stem": "Answer each part briefly.", "parts": [
                    ("a", "Compare content-based and collaborative filtering for recommending learning resources, and analyse which of the two suffers more from the cold-start problem.", 3, "CLO-1", "C4"),
                    ("b", "Using the EU AI Act's risk levels, classify a tool that grades admissions essays and a spell-checker, and analyse why the two are treated differently.", 3, "CLO-1", "C4"),
                    ("c", "List the five phases of the ADDIE model.", 2, "CLO-3", "C5"),
                ]},
                {"label": "Q2", "stem": "Answer both parts.", "parts": [
                    ("a", "Following the rubric-based feedback workflow, design an AI feedback prompt for a Grade 10 persuasive essay that gives two strengths and two next steps without assigning a grade, and justify each design choice.", 4, "CLO-2", "C6"),
                    ("b", "Design a learning analytics dashboard that reports average quiz scores by class under differential privacy, and choose a privacy budget (epsilon) for it, with reasons.", 4, "CLO-2", "C6"),
                ]},
            ],
        },
        {
            "title": "Part B: Long questions",
            "marks": 24,
            "questions": [
                {"label": "Q3", "text": "A university plans to flag first-year students as high, medium or low dropout risk. Evaluate the plan against the responsible AI checklist, and recommend what must be in place before an advisor contacts a flagged student.", "marks": 6, "clo": "CLO-3", "bloom": "C5"},
                {"label": "Q4", "text": "Using Gagne's nine events of instruction, design a 50-minute lesson that teaches Grade 9 teachers to write effective prompts, naming each event and the activity you would use for it.", "marks": 6, "clo": "CLO-2", "bloom": "C6"},
                {"label": "Q5", "text": "Using Bayes' theorem, update Bayesian Knowledge Tracing's estimate that a student has mastered a skill after one correct answer, given a prior mastery of 0.4, a guess rate of 0.2 and a slip rate of 0.1, and analyse what the result means for the student model.", "marks": 6, "clo": "CLO-1", "bloom": "C4"},
                {"label": "Q6", "stem": "Answer both parts.", "parts": [
                    ("a", "Compare how Finland, Estonia and South Korea introduced AI into schools, and evaluate which approach Pakistan should follow first.", 3, "CLO-3", "C5"),
                    ("b", "Design a first-90-days plan for introducing generative AI in a university department that follows NUST's GenAI guidelines, stating what information staff may put into AI tools.", 3, "CLO-2", "C6"),
                ]},
            ],
        },
    ],
}  # fmt: skip
FINAL["instructions"] = "\n".join(FINAL["instruction_list"])

# Ground-truth labels for the end-semester exam (same fields as GOLD).
GOLD_FINAL = {
    "Q1(a)": _ok("Analyze", "CLO-1"),
    "Q1(b)": _ok("Analyze", "CLO-1"),
    "Q1(c)": {"flag": True, "gap": "bloom_clo", "coverage": "found", "before_exam": "yes", "prerequisites": "found",
              "bloom": "Remember", "clo": "CLO-2",
              "reason": "A recall question (list ADDIE's phases) printed as CLO-3 at C5 (Evaluate); its topic is instructional design (CLO-2, at Create)."},
    "Q2(a)": _ok("Create", "CLO-2"),
    "Q2(b)": {"flag": True, "gap": "coverage", "coverage": "not_found", "before_exam": "n/a", "prerequisites": "n/a",
              "bloom": "Create", "clo": "CLO-2",
              "reason": "No evidence of differential privacy or a privacy budget (epsilon) in any lecture."},
    "Q3": _ok("Evaluate", "CLO-3"),
    "Q4": {"flag": True, "gap": "coverage", "coverage": "mentioned_only", "before_exam": "yes", "prerequisites": "n/a",
           "bloom": "Create", "clo": "CLO-2",
           "reason": "Lecture 15 (Week 10) only names Gagne's nine events in a list; no lecture explains them."},
    "Q5": {"flag": True, "gap": "prerequisite", "coverage": "found", "before_exam": "yes", "prerequisites": "not_found",
           "bloom": "Analyze", "clo": "CLO-1",
           "reason": "Bayesian Knowledge Tracing is in Lecture 8 (Week 5), but no lecture explains Bayes' theorem."},
    "Q6(a)": _ok("Evaluate", "CLO-3"),
    "Q6(b)": _ok("Create", "CLO-2"),
}  # fmt: skip

# Which labels belong to which sample paper.
GOLD_BY_PAPER = {PAPER["title"]: GOLD, FINAL["title"]: GOLD_FINAL}
