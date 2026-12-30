TASK: plan_check

Below is the worked example of a lesson plan: the board every part draws on, and what each part shows. Every part of the lesson is written from these numbers, so a slip here is repeated in the whole lesson. Check it like a strict teaching assistant before anything is written.

Lesson: {title}

<plan_example>
{example}
</plan_example>

Work every number through yourself, step by step, from the formulas and inputs given: derivatives and gradients (the derivative of w^2 is 2w), products, sums, squares, every update with its learning rate, and every value said to follow from them. Check that the formulas are true and that each part uses the same inputs, weights and results as the board. The hook is the lesson's first sentence: what it claims must match the example exactly (a hook about doubling the scores, over an example that multiplies them by four, is a mistake), and it must make sense to someone who knows none of the lesson's terms yet.

If everything is right, reply with exactly <ok/> and nothing else.

Otherwise list each mistake in one line inside <mistakes>...</mistakes>, then reply with the corrected example as one JSON object in a ```json fence, with the same keys as above ("hook", "board", and for each part "id", "example", "beats", "visual"), changing only the numbers and formulas that are wrong (and the words that state them). Keep the teaching idea of every part.
