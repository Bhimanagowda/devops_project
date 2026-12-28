CREATE TABLE IF NOT EXISTS public.students (
  id SERIAL PRIMARY KEY,
  student_name VARCHAR(150) NOT NULL,
  class_name VARCHAR(50) NOT NULL,
  subject1_mark INTEGER NOT NULL,
  subject2_mark INTEGER NOT NULL,
  profile_image_key VARCHAR(512),
  marks_card_key VARCHAR(512),
  video_key VARCHAR(512),
  result VARCHAR(10) GENERATED ALWAYS AS (
    CASE
      WHEN subject1_mark >= 35 AND subject2_mark >= 35 THEN 'Pass'
      ELSE 'Fail'
    END
  ) STORED
);
