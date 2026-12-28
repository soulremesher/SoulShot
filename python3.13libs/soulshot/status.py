"""User-controlled workflow states, independent of render/job execution."""
OMITTED = 'Omitted'
STATES = ('Pending', 'In Progress', 'Review', 'Complete', OMITTED)
SECTION = {'Pending':'layout', 'In Progress':'camera_anim',
           'Review':'shading', 'Complete':'render'}

def label(value):
    # Preserve older stage names and user-defined labels until explicitly edited.
    return (value or '').strip() or 'Pending'


def is_omitted(value):
    return label(value).casefold() == OMITTED.casefold()
